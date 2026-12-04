"""Personal Rithmic ticker-plant connection. Execution plants are never opened."""
import asyncio
import logging
import uuid
from decimal import Decimal

from .base import MarketError

GATEWAYS = {"New York":"rprotocol-nyc.rithmic.com:443", "Chicago":"rprotocol.rithmic.com:443"}


def fixed(price):
    return str(round(Decimal(str(price)) * 10**9))


def timestamp(row):
    return str(int(row.ssboe)*10**9 + int(row.usecs)*1000)


def order_changes(row):
    for i, ident in enumerate(row.exchange_order_id):
        if i >= len(row.update_type) or not ident:
            continue
        action = {1:"A",2:"M",3:"C"}.get(row.update_type[i])
        if not action:
            continue
        yield {"order_id":ident,"action":action,"ts_event":timestamp(row),"flags":0,
               "price":fixed(row.depth_price[i]) if i<len(row.depth_price) else None,
               "size":0 if action=="C" else row.depth_size[i] if i<len(row.depth_size) else 0,
               "side":{1:"B",2:"A"}.get(row.transaction_type[i]) if i<len(row.transaction_type) else None}


def price_update(levels, row):
    if row.update_type in (1,2,3):
        levels["bid"].clear()
        levels["ask"].clear()
    for side in ("bid","ask"):
        for i, (price, qty) in enumerate(zip(getattr(row,side+"_price"),getattr(row,side+"_size"))):
            if qty:
                counts = getattr(row,side+"_orders")
                levels[side][price] = (qty, counts[i] if i<len(counts) else None)
            else:
                levels[side].pop(price,None)
    bids = sorted(levels["bid"],reverse=True)[:10]
    asks = sorted(levels["ask"])[:10]
    result = [{} for _ in range(max(len(bids),len(asks)))]
    for side, prices in (("bid",bids),("ask",asks)):
        for i, p in enumerate(prices):
            size, count = levels[side][p]
            result[i].update({side+"_px":fixed(p),side+"_sz":size,side+"_ct":count})
    return {"levels":result,"flags":0,"ts_event":timestamp(row)}


class Rithmic:
    name = "rithmic"
    title = "Rithmic"
    closed = False

    def __init__(self, credentials):
        from async_rithmic import RithmicClient
        from async_rithmic.objects import ReconnectionSettings, RetrySettings
        # The vendor client logs login messages at DEBUG. Credentials stay in memory.
        # This SDK includes the login request in exception tracebacks. Report sanitized errors through our routes.
        logging.getLogger("rithmic").setLevel(logging.CRITICAL + 1)
        self.client = RithmicClient(user=credentials["user"], password=credentials["password"],
            system_name=credentials["system"], app_name=credentials["app"], app_version=credentials.get("version") or "1.0",
            url=GATEWAYS[credentials["gateway"]], reconnection_settings=ReconnectionSettings(max_retries=0),
            retry_settings=RetrySettings(max_retries=1,timeout=12))
        self.ticker = self.client.plants["ticker"]
        self.ticker.logger.setLevel(logging.CRITICAL + 1)
        self._requests = {}
        original=self.ticker._process_response
        async def receive(row):
            if row.template_id == 77:
                await self._lost()
            tags=getattr(row,"user_msg",())
            rid=tags[0] if tags else ""
            pending=self._requests.get(rid)
            if pending and row.template_id==pending[0]:
                expected, result, done = pending
                if done.done():return True
                if getattr(row,"exchange","") or getattr(row,"symbol",""):
                    result.append(row)
                if row.rp_code:
                    code=row.rp_code[0]
                    if code in ("0","7"):
                        done.set_result(result)
                    else:
                        done.set_exception(MarketError("Rithmic declined this market-data request. Check your exchange permissions."))
                return True
            return await original(row)
        self.ticker._process_response=receive
        self._listeners = {}
        self._markets = []
        self._lock = asyncio.Lock()
        self.client.on_market_depth += self._event
        self.client.on_order_book += self._event
        self.client.on_tick += self._trade
        self.client.on_disconnected += self._lost

    async def _request(self,template,**fields):
        tag=uuid.uuid4().hex
        done=asyncio.get_running_loop().create_future()
        self._requests[tag]=(template+1,[],done)
        try:
            await self.ticker._send_request(template_id=template,user_msg=[tag],**fields)
            return await asyncio.wait_for(done,12)
        finally:
            self._requests.pop(tag,None)

    async def connect(self):
        from async_rithmic.enums import SysInfraType
        await asyncio.wait_for(self.client.connect(plants=[SysInfraType.TICKER_PLANT]), 18)
        return await self.markets(True)

    async def markets(self, refresh=False):
        if refresh or not self._markets:
            rows = await self._request(342,user=self.client.credentials["user"])
            self._markets = [{"id":m,"name":m} for m in sorted({r.exchange for r in rows if r.exchange and r.entitlement_flag==1})]
        return self._markets

    async def levels(self, market):
        if market not in {m["id"] for m in await self.markets()}:
            raise MarketError("This exchange is outside this Rithmic login’s permissions.")
        return [2,3]

    async def page(self, market, query, cursor, limit=40, refresh=False):
        await self.levels(market)
        if not query:
            return {"items":[],"next":"","message":"Search for a contract or product code, for example ES."}
        from async_rithmic.enums import SearchPattern
        rows = await self._request(109,search_text=query, exchange=market, pattern=SearchPattern.CONTAINS)
        items = {r.symbol:r.symbol_name or r.symbol for r in rows if r.symbol and r.exchange==market}
        start = int(cursor or 0)
        keys = sorted(items)[start:start+limit+1]
        return {"items":[{"symbol":s,"name":items[s]} for s in keys[:limit]],"next":str(start+limit) if len(keys)>limit else ""}

    @staticmethod
    def _enqueue(q, event):
        if q.full():
            while not q.empty():
                q.get_nowait()
            q.put_nowait(MarketError("Rithmic updates exceeded the display buffer. Reopen the book for a fresh snapshot."))
        else:
            q.put_nowait(event)

    async def _event(self, row):
        level = 3 if row.template_id==160 else 2
        for q in self._listeners.get((row.exchange,row.symbol,level),()):
            self._enqueue(q,row)

    async def _trade(self, data):
        if data.get("is_snapshot") or data.get("trade_price") is None or not data.get("trade_size"):
            return
        event = {"action":"T","order_id":data.get("exchange_order_id"),"flags":0,
                 "ts_event":str(int(data.get("ssboe",0))*10**9 + int(data.get("usecs",0))*1000),
                 "price":fixed(data["trade_price"]),"size":data["trade_size"],"side":None}
        for q in self._listeners.get((data.get("exchange"),data.get("symbol"),3),()):
            self._enqueue(q,event)

    async def _lost(self, *args):
        for sinks in self._listeners.values():
            for q in sinks:
                self._enqueue(q,MarketError("Rithmic disconnected. Reconnect your data provider."))

    async def _subscription(self, market, symbol, level, enabled):
        # Each acknowledgement belongs to this request, including entitlement refusals.
        args = {"exchange":market,"symbol":symbol,"request":1 if enabled else 2}
        if level==2:
            await self._request(100,update_bits=4,**args)
        else:
            await self._request(117,**args)

    async def book(self, market, symbol, level):
        await self.levels(market)
        q = asyncio.Queue(8192)
        key = (market,symbol,level)
        seq = 0
        try:
            async with self._lock:
                sinks=self._listeners.setdefault(key,set())
                if sinks:
                    # Depth images are per subscription. Each viewer must start from a known image.
                    raise MarketError("This Rithmic book is open in another window.")
                sinks.add(q)
                await self._subscription(market,symbol,level,True)
            yield {"type":"snapshot_begin","epoch":1}
            if level==3:
                rows=await self._request(115,symbol=symbol,exchange=market)
                at = {}
                for r in rows:
                    if r.symbol!=symbol or r.exchange!=market:
                        continue
                    side = {1:"B",2:"A"}.get(r.depth_side)
                    if side:
                        at[(side,fixed(r.depth_price))]=r.sequence_number
                    yield {"type":"snapshot_orders","orders":[{"action":"A","flags":32,"order_id":ident,"side":side,
                           "price":fixed(r.depth_price),"size":qty} for ident,qty in zip(r.exchange_order_id,r.depth_size)]}
                yield {"type":"snapshot_end","sequence":0}
                try:
                    await self.ticker.subscribe_to_market_data(symbol,market,1)
                except Exception:
                    pass
            levels = {"bid":{},"ask":{}}
            ready = False
            while not self.closed:
                row = await q.get()
                if isinstance(row,Exception):
                    raise row
                if level==2:
                    record=price_update(levels,row)
                    if row.update_type in (4,5):
                        continue
                    if not ready:
                        yield {"type":"snapshot_book","record":record}
                        yield {"type":"snapshot_end","sequence":0}
                        ready=True
                    else:
                        seq+=1
                        yield {"type":"mbp10","sequence":seq,"record":record}
                else:
                    for record in ([row] if isinstance(row,dict) else order_changes(row)):
                        if not isinstance(row,dict) and row.sequence_number and row.sequence_number<=at.get((record["side"],record["price"]),0):
                            continue
                        seq+=1
                        yield {"type":"mbo","sequence":seq,"record":record}
        finally:
            async with self._lock:
                sinks=self._listeners.get(key,set())
                if q in sinks:
                    sinks.discard(q)
                    self._listeners.pop(key,None)
                    if not self.closed:
                        try:
                            await asyncio.wait_for(self._subscription(market,symbol,level,False),3)
                            if level==3:
                                await self.ticker.unsubscribe_from_market_data(symbol,market,1)
                        except Exception:
                            pass

    async def close(self):
        self.closed=True
        await self._lost()
        await self.client.disconnect()


async def systems_at(gateway):
    """Rithmic's public pre-login system directory; no ticker seat is opened."""
    from async_rithmic.client import _setup_ssl_context
    from async_rithmic import protocol_buffers as pb
    from websockets import connect
    req=pb.request_rithmic_system_info_pb2.RequestRithmicSystemInfo(template_id=16)
    raw=req.SerializeToString()
    async with connect("wss://"+GATEWAYS[gateway],ssl=_setup_ssl_context(),open_timeout=7) as ws:
        await ws.send(len(raw).to_bytes(4,"big")+raw)
        async def receive():
            while True:
                packet=await ws.recv()
                row=pb.response_rithmic_system_info_pb2.ResponseRithmicSystemInfo.FromString(packet[4:])
                if row.template_id==17 and list(row.rp_code)==["0"]:
                    return list(row.system_name)
        return await asyncio.wait_for(receive(),8)
