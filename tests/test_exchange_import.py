from datetime import datetime, timedelta
import hashlib
from types import SimpleNamespace

import httpx
import pytest

from lse_terminal.engine import exchange_import as imports
from lse_terminal.engine import lse_import, market_account
from lse_terminal.providers import userdata

TODAY = datetime.now(imports.UTC).date()
START = (TODAY - timedelta(days=35)).isoformat()
END = (TODAY - timedelta(days=1)).isoformat()
JOB = '1' * 32


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(userdata.cfg, 'config_dir', lambda: tmp_path)
    monkeypatch.setattr(userdata.cfg, 'get_lse_api_key', lambda: 'fixture-account')
    monkeypatch.setattr(market_account, 'get_lse_api_key', lambda: 'fixture-account')
    monkeypatch.setattr(market_account, 'linked', lambda primary: {'cme': 'fixture-cme', 'nasdaq': 'fixture-nasdaq'})
    monkeypatch.setattr(imports.Archive, 'pace', imports.Archive.current)
    monkeypatch.setattr(lse_import, '_active', False)


class Body(httpx.SyncByteStream):
    def __init__(self, data):
        self.data = data

    def __iter__(self):
        yield self.data


class Fixture:
    def __init__(self, market='nasdaq', product='trades'):
        self.market = market
        self.product = product
        self.levels = ['L1', 'L2', 'L3']
        self.months = 12
        self.consumed = 0
        self.calls = []
        self.pages = []
        self.failures = {}
        self.refuse_wide = False
        self.bad_hash = False
        self.legacy_job = False
        self.headers_override = {}
        self.actual_columns = None
        self.actual_records = None

    def __call__(self, request):
        assert request.headers['X-API-Key'] == f'fixture-{self.market}'
        path = request.url.path.removeprefix('/v3/')
        self.calls.append(path)
        if path == 'usage':
            return httpx.Response(200, json={
                'markets': [self.market], 'levels': {self.market: self.levels},
                'history': {self.market: {'l1': self.months, 'l2': 12, 'l3': 12}},
                'calls_per_minute': 60, 'rows': {'per_day': 5, 'used_today': self.consumed},
            })
        if path == 'markets':
            return httpx.Response(200, json={'markets': [{'folder': self.market,
                'enabled': True, 'allowed': True, 'capabilities': dict.fromkeys(imports.LEVELS, True)}]})
        if path == 'pairs':
            assert request.url.params['offset'] == '2'
            assert request.url.params['q'] == 'ES'
            return httpx.Response(200, json={'pairs': [{'symbol': 'ESZ5', 'name': 'Example', 'active': False}], 'total': 5})
        if path == 'export':
            params = request.url.params
            assert params['market'] == self.market and params['data'] == self.product
            assert params['prepare'] == '1' and params['format'] == 'csv'
            parse = imports._bound if 'T' in params['from'] else imports.date.fromisoformat
            first, last = parse(params['from']), parse(params['to'])
            self.pages.append((first, last))
            if len(self.pages) in self.failures:
                status, code = self.failures[len(self.pages)]
                return httpx.Response(status, json={'code': code})
            if self.refuse_wide and (last - first).days > 15:
                return httpx.Response(413, json={'code': 'export-too-wide'})
            self.day = params['from'][:10]
            if self.legacy_job:
                return httpx.Response(202, json={'status': 'ready', 'job_id': JOB, 'bytes': 240})
        else:
            assert self.legacy_job and path == f'jobs/{JOB}/file'
        cols = self.actual_columns or ','.join(imports.HEADERS[self.product])
        if self.actual_records is not None:
            records = self.actual_records
        elif self.product == 'candles':
            records = f'{self.day} 11:00:00,2,4,1,3,5,6\n'
        elif self.product == 'orders':
            records = f'{self.day} 11:00:00.123456789,A,B,18446744073709551614,2.25,7\n'
        else:
            records = (f'{self.day} 11:00:00.123456789,2.25,7,T\n'
                       f'{self.day} 11:00:00.123456789,2.26,8,T\n')
        data = (cols + '\n' + records).encode()
        sha = hashlib.sha256(data).hexdigest()
        if self.bad_hash:
            sha = '0' * 64
        headers = {'content-type': 'text/csv; charset=utf-8', 'content-length': str(len(data)),
                   'x-export-rows': '5392', 'x-checksum-sha256': sha, **self.headers_override}
        return httpx.Response(200, headers=headers, stream=Body(data))

    def archive(self):
        return imports.Archive('fixture-account', self.market, transport=httpx.MockTransport(self))

    def body(self, **kwargs):
        return SimpleNamespace(**dict(dict(dataset=self.market, symbol='ESZ5' if self.market == 'cme' else 'AAPL',
                                           product=self.product, timeframe='1m', start=START, end=END, folder=' Research '),
                                       **kwargs))


def test_cme_product_entitlement_catalogue_and_date_bounds():
    fixture = Fixture('cme')
    fixture.levels = ['L1']
    archive = fixture.archive()
    try:
        assert archive.overview(userdata)['products'] == ['candles', 'trades', 'quotes']
        assert archive.catalogue('cme', 'ES', 2, 1) == {
            'rows': [{'symbol': 'ESZ5', 'name': 'Example', 'active': False}], 'total': 5, 'next': 3}
        with pytest.raises(imports.ImportProblem, match='does not include') as denied:
            imports.prepare(archive, fixture.body(product='orders'), userdata)
        assert denied.value.status == 403
        with pytest.raises(imports.ImportProblem, match='trading dates'):
            imports.prepare(archive, fixture.body(start=''), userdata)
        fixture.months = 1
        with pytest.raises(imports.ImportProblem, match='history starts'):
            imports.prepare(archive, fixture.body(), userdata)
        assert 'export' not in fixture.calls
    finally:
        archive.close()


def test_paged_verified_candles_and_413_repartition():
    fixture = Fixture('cme', 'candles')
    fixture.refuse_wide = True
    archive = fixture.archive()
    try:
        spec = imports.prepare(archive, fixture.body(), userdata)
        job = {}
        imports.download(archive, spec, userdata, job)
        assert job['status'] == 'done' and job['entry']['rows'] == 3
        assert job['entry']['kind'] == 'ohlcv'
        first, *successful = fixture.pages
        assert first[0] == successful[0][0]
        assert successful[-1][1].isoformat() == END
        assert all(right[0] - left[1] == timedelta(days=1) for left, right in zip(successful, successful[1:]))
        assert userdata.dataset_path(job['entry']['symbol']).read_text().splitlines()[0] == 'ts,open,high,low,close,volume,trades'
    finally:
        archive.close()


def test_nasdaq_raw_trades_with_same_timestamp_and_empty_page():
    fixture = Fixture()
    fixture.failures = {2: (404, 'data-unavailable')}
    archive = fixture.archive()
    try:
        job = {}
        imports.download(archive, imports.prepare(archive, fixture.body(), userdata), userdata, job)
        entry = job['entry']
        assert entry['rows'] == 2 and entry['source_product'] == 'trades'
        rows = userdata.dataset_path(entry['symbol']).read_text().splitlines()
        assert rows[1].endswith('.123456789,2.25,7,T')
        assert rows[2].endswith('.123456789,2.26,8,T')
    finally:
        archive.close()


@pytest.mark.parametrize("legacy", [False, True])
def test_streamed_and_prepared_responses_preserve_the_venue_aggressor(legacy):
    fixture = Fixture()
    fixture.legacy_job = legacy
    fixture.actual_columns = '"time","price","size","kind","aggressor"'
    fixture.actual_records = f'{END} 14:30:00.550005201,12.75,7,"trade","sell"\n'
    archive = fixture.archive()
    try:
        body = fixture.body(start=END + 'T14:30:00Z', end=END + 'T14:30:01Z')
        job = {}
        imports.download(archive, imports.prepare(archive, body, userdata), userdata, job)
        entry = job['entry']
        assert entry['requested_end_inclusive'] is False and entry['rows'] == 1
        assert entry['columns'] == ['time', 'price', 'size', 'kind', 'aggressor']
        assert userdata.dataset_path(entry['symbol']).read_text().splitlines()[1].endswith('550005201,12.75,7,trade,sell')
        assert fixture.calls.count('export') == 1
        assert (f'jobs/{JOB}/file' in fixture.calls) is legacy
    finally:
        archive.close()


def test_daily_candle_keeps_trading_date_and_trade_count_overnight():
    fixture = Fixture('cme', 'candles')
    fixture.actual_columns = 'time,open,high,low,close,volume,trades,date'
    day = END
    overnight = (imports.date.fromisoformat(day) - timedelta(days=1)).isoformat()
    fixture.actual_records = f'{overnight} 23:00:00,2,4,1,3,5,6,{day}\n'
    archive = fixture.archive()
    try:
        body = fixture.body(start=day, end=day, timeframe='1d')
        job = {}
        imports.download(archive, imports.prepare(archive, body, userdata), userdata, job)
        entry = job['entry']
        assert entry['requested_end_inclusive'] and entry['rows'] == 1
        assert entry['columns'][-2:] == ['trades', 'date']
        assert userdata.dataset_path(entry['symbol']).read_text().splitlines()[1].endswith(',6,' + day)
        assert len(userdata.UserDataProvider().candles(entry['symbol'], '1d')) == 1
    finally:
        archive.close()


def test_timestamp_end_is_exclusive_and_failure_leaves_library_empty():
    fixture = Fixture(product='orders')
    fixture.actual_records = f'{END} 14:30:01.000000000,A,B,12345#1,2.25,7\n'
    archive = fixture.archive()
    try:
        body = fixture.body(start=END + 'T14:30:00Z', end=END + 'T14:30:01Z')
        with pytest.raises(imports.ImportProblem, match='outside'):
            imports.download(archive, imports.prepare(archive, body, userdata), userdata, {})
        assert not userdata.load_manifest()
    finally:
        archive.close()


@pytest.mark.parametrize("length", ["1", "270", "wrong"])
def test_direct_file_length_is_checked_before_any_dataset_is_committed(length):
    fixture = Fixture()
    fixture.headers_override['content-length'] = length
    archive = fixture.archive()
    try:
        with pytest.raises(imports.ImportProblem):
            imports.download(archive, imports.prepare(archive, fixture.body(start=END), userdata), userdata, {})
        assert not userdata.load_manifest() and not list(userdata.data_dir().glob('*'))
    finally:
        archive.close()


@pytest.mark.parametrize('fault', ['checksum', 'quota', 'upstream_break'])
def test_failure_does_not_save_partial_archive(fault):
    fixture = Fixture()
    fixture.bad_hash = fault == 'checksum'
    fixture.consumed = 5 if fault == 'quota' else 0
    if fault == 'upstream_break':
        fixture.failures = {2: (429, 'rows-exhausted')}
    archive = fixture.archive()
    try:
        with pytest.raises(imports.ImportProblem) as error:
            imports.download(archive, imports.prepare(archive, fixture.body(), userdata), userdata, {})
        assert error.value.status == (502 if fault == 'checksum' else 429)
        assert not userdata.load_manifest()
        assert not list(userdata.data_dir().glob('*'))
        if fault == 'quota':
            assert fixture.pages == []
    finally:
        archive.close()


def test_terminal_routes_save_and_display_entitled_order_events(monkeypatch):
    from time import monotonic, sleep

    from fastapi.testclient import TestClient
    from lse_terminal.engine.server import create_app

    fixture = Fixture(product='orders')
    constructor = imports.Archive
    monkeypatch.setattr(imports, 'Archive', lambda key, market, **options: constructor(
        key, market, transport=httpx.MockTransport(fixture), **options))
    with TestClient(create_app(), base_url='http://127.0.0.1:7787') as terminal:
        access = terminal.get('/api/lse/databank', params={'source': 'nasdaq'})
        assert access.status_code == 200, access.text
        assert 'orders' in access.json()['products']
        response = terminal.post('/api/lse/databank/import', json={
            **vars(fixture.body(start=END)), 'source': 'nasdaq'})
        assert response.status_code == 200, response.text
        job_url = '/api/lse/databank/import/' + response.json()['job_id']
        deadline = monotonic() + 3
        while monotonic() < deadline:
            job = terminal.get(job_url).json()
            if job['status'] in ('done', 'failed'):
                break
            sleep(0.02)
        assert job['status'] == 'done', job
        entry = job['entry']
        assert entry['kind'] == 'archive' and entry['source_product'] == 'orders'
        rows = terminal.get(f"/api/data/{entry['symbol']}/rows")
        assert rows.status_code == 200, rows.text
        assert rows.json()['rows'][0]['time'].endswith('.123456789+00:00')
        assert rows.json()['rows'][0]['order_id'] == '18446744073709551614'
        file = terminal.get(entry['download_url'])
        assert file.status_code == 200 and 'attachment' in file.headers['content-disposition']
        assert b'18446744073709551614' in file.content
        assert userdata.load_manifest()[entry['symbol']]['requested_end_inclusive'] is True
