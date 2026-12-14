"""Desktop-owned data connections, with independent instrument selection for charts and depth."""
import asyncio
import ctypes
import inspect
import json
import os
import tempfile
from pathlib import Path

from fastapi import HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from . import source_listing
from .config import config_dir
from lse_terminal.providers.personal.base import MarketError
from lse_terminal.providers.personal.databento import Databento
from lse_terminal.providers.personal.massive import Massive
from lse_terminal.providers.personal.rithmic import GATEWAYS, Rithmic

FACTORIES = {"databento":Databento, "massive":Massive, "rithmic":Rithmic}


def protect(data, decrypt=False):
    from ctypes import wintypes
    class Blob(ctypes.Structure):
        _fields_ = [("length",wintypes.DWORD),("data",ctypes.POINTER(ctypes.c_ubyte))]
    buffer=ctypes.create_string_buffer(data)
    src=Blob(len(data),ctypes.cast(buffer,ctypes.POINTER(ctypes.c_ubyte)))
    dst=Blob()
    fn=ctypes.windll.crypt32.CryptUnprotectData if decrypt else ctypes.windll.crypt32.CryptProtectData
    if not fn(ctypes.byref(src),None,None,None,None,1,ctypes.byref(dst)):
        raise OSError("Windows could not access this user’s credential store.")
    try:
        return ctypes.string_at(dst.data,dst.length)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(dst.data,ctypes.c_void_p))


def key_file(vendor):
    return config_dir() / ("personal-"+vendor+".dpapi")


def save_key(vendor, key):
    path=key_file(vendor)
    if key is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(exist_ok=True,parents=True)
    sealed=protect(key.encode())
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        tmp=Path(f.name)
    try:
        tmp.write_bytes(sealed)
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)


async def invoke(fn,*args):
    if inspect.iscoroutinefunction(fn):
        return await fn(*args)
    return await asyncio.to_thread(fn,*args)


def register(app, guard, json_body, registry):
    sources={}
    locks={name:asyncio.Lock() for name in FACTORIES}
    app.state.personal_sources=sources
    # Restore REST clients locally. A saved Rithmic password never opens a second seat on startup.
    if os.name=="nt" and not os.environ.get("LSE_TERMINAL_HOSTED"):
        for name, factory in (("databento",Databento),("massive",Massive)):
            try:
                key=protect(key_file(name).read_bytes(),True).decode()
                settings=json.loads(key) if key.startswith("{") else {"key":key}
                src=factory(settings["key"])
                if name=="databento":
                    src.allow_metered_history=settings.get("paid_history") is True
                sources[name]=src
                registry.register(src)
            except (OSError,UnicodeError,ValueError,KeyError,TypeError):
                pass

    def lookup(vendor):
        if vendor not in FACTORIES:
            raise HTTPException(404,"Unknown market-data provider.")
        if vendor not in sources:
            raise HTTPException(409,"Connect this data provider first.")
        return sources[vendor]

    async def guarded(fn,*args):
        try:
            return await invoke(fn,*args)
        except MarketError as e:
            raise HTTPException(e.status,str(e)) from None
        except Exception:
            raise HTTPException(502,"The provider could not complete this request. Check the connection and market permissions.") from None

    @app.get("/api/market-data")
    async def status(request:Request):
        guard(request,False)
        return {"connected":list(sources), "remember":os.name=="nt", "gateways":list(GATEWAYS), "paid_history":getattr(sources.get("databento"),"allow_metered_history",False)}

    @app.get("/api/market-data/rithmic/systems")
    async def systems(request:Request,gateway:str=Query(max_length=40)):
        guard(request,False)
        if gateway not in GATEWAYS:
            raise HTTPException(400,"Choose a Rithmic gateway.")
        from lse_terminal.providers.personal.rithmic import systems_at
        return {"systems":await guarded(systems_at,gateway)}

    @app.post("/api/market-data/{vendor}")
    async def connect(vendor:str,request:Request):
        guard(request)
        if vendor not in FACTORIES:
            raise HTTPException(404,"Unknown provider.")
        data=await json_body(request)
        async with locks[vendor]:
            if vendor=="rithmic":
                if vendor in sources:
                    raise HTTPException(409,"Disconnect the existing personal Rithmic session before signing in again.")
                fields={k:str(data.get(k) or "").strip() for k in ("user","password","app","system","gateway","version")}
                if fields["gateway"] not in GATEWAYS or any(not fields[k] or len(fields[k])>256 for k in ("user","password","app","system")):
                    raise HTTPException(400,"Enter the Rithmic login, system, gateway and registered application name.")
                key=None
            else:
                key=data.get("key")
                if not isinstance(key,str) or not 5<=len(key.strip())<=256 or not key.strip().isascii() or any(c.isspace() for c in key.strip()):
                    raise HTTPException(400,"Enter a valid provider API key.")
                key=key.strip()
            src=None
            try:
                src=FACTORIES[vendor](fields if vendor=="rithmic" else key)
                if vendor=="databento":
                    src.allow_metered_history=data.get("paid_history") is True
                markets=await guarded(src.connect if vendor=="rithmic" else src.markets)
                if not markets:
                    raise HTTPException(403,"The provider returned no enabled markets for this account.")
                if vendor!="rithmic":
                    settings=json.dumps({"key":key,"paid_history":getattr(src,"allow_metered_history",False)})
                    await asyncio.to_thread(save_key,vendor,settings if os.name=="nt" and data.get("remember") is True else None)
                    registry.register(src)
                old=sources.get(vendor)
                sources[vendor]=src
                if old:
                    await invoke(old.close)
                return {"connected":True,"markets":markets}
            except Exception as exc:
                if src and sources.get(vendor) is not src:
                    await invoke(src.close)
                if isinstance(exc, HTTPException):
                    raise
                raise HTTPException(502,"Unable to open this provider connection.") from None

    @app.put("/api/market-data/databento/history")
    async def history_setting(request:Request):
        guard(request)
        data=await json_body(request)
        if not isinstance(data.get("enabled"),bool):
            raise HTTPException(400,"Choose whether this key may use paid historical data.")
        async with locks["databento"]:
            src=lookup("databento")
            enabled=data["enabled"]
            if os.name=="nt" and key_file("databento").exists():
                await asyncio.to_thread(save_key,"databento",json.dumps({"key":src._key,"paid_history":enabled}))
            src.allow_metered_history=enabled
        return {"enabled":enabled}

    @app.delete("/api/market-data/{vendor}")
    async def disconnect(vendor:str,request:Request):
        guard(request,False)
        if vendor not in FACTORIES:
            raise HTTPException(404,"Unknown provider.")
        async with locks[vendor]:
            await asyncio.to_thread(save_key,vendor,None)
            src=sources.pop(vendor,None)
            if src:
                if vendor!="rithmic":
                    registry.unregister(vendor)
                await invoke(src.close)
        return {"connected":False}

    @app.get("/api/market-data/{vendor}/markets")
    async def markets(vendor:str,request:Request,refresh:bool=False):
        guard(request,False)
        return {"items":source_listing.describe(vendor,await guarded(lookup(vendor).markets,refresh))}

    @app.get("/api/market-data/{vendor}/symbols")
    async def symbols(vendor:str,request:Request,market:str=Query(min_length=1,max_length=128),
                      q:str=Query("",max_length=128),cursor:str=Query("",max_length=8192),
                      limit:int=Query(40,ge=1,le=100),refresh:bool=False):
        guard(request,False)
        src=lookup(vendor)
        term=q.strip()
        # The vendor's own page first: it starts and refreshes its index and says what it is waiting for. Then our
        # archive's names and photos on its rows (source_listing.py); and a search also finds a company by its
        # name, over the dataset's own tickers, wherever that list is to hand.
        page=await guarded(src.page,market,term,cursor,limit,refresh)
        names=await asyncio.to_thread(src.symbols,market) if vendor=="databento" and not page.get("loading") else None
        if names:
            page={**page,"total":len(names)}
            if term and source_listing.kind_of(market)==source_listing.STOCKS:
                found=await asyncio.to_thread(source_listing.by_name,names,term,cursor,limit,2.5)
                if found is not None:
                    page={**page,**found}
        return await asyncio.to_thread(source_listing.dress,vendor,market,page,2.5)

    @app.get("/api/market-data/{vendor}/levels")
    async def levels(vendor:str,market:str,request:Request):
        guard(request,False)
        return {"levels":await guarded(lookup(vendor).levels,market)}

    @app.post("/api/market-data/{vendor}/select")
    async def select(vendor:str,request:Request):
        guard(request)
        src=lookup(vendor)
        if vendor=="rithmic":
            raise HTTPException(400,"Use the Rithmic connection for the order book.")
        data=await json_body(request)
        market,symbol,name=(str(data.get(k) or "").strip() for k in ("market","symbol","name"))
        if not market or not symbol or len(market)>128 or len(symbol)>192 or len(name)>512:
            raise HTTPException(400,"Choose an instrument from the provider list.")
        return {"symbol":await guarded(src.select,market,symbol,name),"levels":await guarded(src.levels,market)}

    @app.get("/api/market-data/{vendor}/book")
    async def book(vendor:str,request:Request,market:str,symbol:str=Query(min_length=1,max_length=192),level:int=Query(ge=1,le=3)):
        guard(request,False)
        src=lookup(vendor)
        if level not in await guarded(src.levels,market):
            raise HTTPException(403,"This provider does not offer this depth format for the selected market.")
        async def frames():
            stream=src.book(market,symbol,level)
            try:
                async for packet in stream:
                    if sources.get(vendor) is not src:
                        break
                    yield json.dumps(packet,separators=(",",":"))+"\n"
            except Exception as e:
                note=str(e) if isinstance(e,MarketError) else "The provider declined or closed this depth subscription."
                yield json.dumps({"type":"terminal_error","message":note,"retry":False})+"\n"
            finally:
                await stream.aclose()
        return StreamingResponse(frames(),media_type="application/x-ndjson",headers={"Cache-Control":"no-store"})

    @app.on_event("shutdown")
    async def shutdown():
        await asyncio.gather(*(invoke(src.close) for src in sources.values()),return_exceptions=True)
