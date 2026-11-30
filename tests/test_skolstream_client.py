"""Запросы к SkolStream без redirect_uri: шлюз перед SkolStream блокирует адреса https://… в параметрах."""

import ssl
from importlib.resources import files
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from sk_common.skolstream import HttpSkolstreamClient


def _client() -> HttpSkolstreamClient:
    return HttpSkolstreamClient('https://skolstream.test/', 'client', 'secret', 'token', 5)


def test_authorize_url_has_no_redirect_uri():
    url = urlparse(_client().authorize_url('state-1', 'challenge-1'))
    query = parse_qs(url.query)
    assert url.path == '/o/authorize/'
    assert 'redirect_uri' not in query and 'https://' not in url.query and 'https%3A' not in url.query
    assert query['code_challenge'] == ['challenge-1'] and query['code_challenge_method'] == ['S256']
    assert query['state'] == ['state-1'] and query['scope'] == ['read']


async def test_exchange_code_has_no_redirect_uri(monkeypatch):
    sent = {}

    class Response:
        def json(self):
            return {'access_token': 'jwt'}

    async def fake_request(method, path, **kwargs):
        sent.update(method=method, path=path, **kwargs)
        return Response()

    client = _client()
    monkeypatch.setattr(client, '_request', fake_request)
    assert await client.exchange_code('code-1', 'verifier-1') == 'jwt'
    assert sent['path'] == '/o/token/' and 'redirect_uri' not in sent['data']
    assert sent['data']['code_verifier'] == 'verifier-1'


@pytest.mark.parametrize(
    ('base_url', 'path', 'uses_ministry_root'),
    [
        ('https://SKOLSTREAM.SK.RU/', '/api/v1/user/me', True),
        ('https://skolstream.sk.ru.example.org/', '/api/v1/user/me', False),
        ('http://skolstream.sk.ru/', '/api/v1/user/me', False),
        ('https://skolstream.sk.ru/', 'https://example.org/', False),
    ],
)
async def test_ministry_ca_is_scoped_to_skolstream(monkeypatch, base_url, path, uses_ministry_root):
    monkeypatch.delenv('SSL_CERT_FILE', raising=False)
    monkeypatch.delenv('SSL_CERT_DIR', raising=False)
    default_roots = set(httpx.create_ssl_context().get_ca_certs(binary_form=True))
    root = files('sk_common').joinpath('certs', 'russian-trusted-root-ca.pem').read_text(encoding='ascii')
    async_client = httpx.AsyncClient

    def mock_client(*, verify, follow_redirects, **kwargs):
        assert follow_redirects is False
        if uses_ministry_root:
            assert isinstance(verify, ssl.SSLContext)
            assert verify.verify_mode == ssl.CERT_REQUIRED and verify.check_hostname
            assert set(verify.get_ca_certs(binary_form=True)) == default_roots | {ssl.PEM_cert_to_DER_cert(root)}
        else:
            assert verify is True
        return async_client(transport=httpx.MockTransport(lambda request: httpx.Response(200)), **kwargs)

    monkeypatch.setattr(httpx, 'AsyncClient', mock_client)
    client = HttpSkolstreamClient(base_url, 'client', 'secret', 'token', 5)
    assert (await client._request('GET', path)).status_code == 200
