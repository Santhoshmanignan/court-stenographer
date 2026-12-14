from io import BytesIO
from zipfile import ZipFile

from starlette.testclient import TestClient

from app import web
from scripts.package_desktop import COMMON, PLATFORMS, build


def test_downloads(monkeypatch):
    async def signed_in(request):
        request.state.tab = "test"
        return True

    client = TestClient(web.app, base_url="https://desk.test")
    login = client.get("/").text
    monkeypatch.setattr(web, "identify", signed_in)
    client.cookies.set(web.COOKIE, "sample")
    desk = client.get("/").text
    for platform, (extras, _) in PLATFORMS.items():
        url = f"/downloads/Court-Stenographer-{platform}.zip"
        assert url in login and url in desk
        result = client.get(url)
        assert result.headers["content-disposition"].startswith("attachment")
        expected = BytesIO()
        build(platform, expected)
        with ZipFile(BytesIO(result.content)) as archive, ZipFile(expected) as fresh:
            assert archive.testzip() is None
            assert archive.namelist() == [
                "Court-Stenographer/" + name
                for name in COMMON + extras + ["START HERE.txt"]
            ]
            for name in archive.namelist():
                assert archive.read(name) == fresh.read(name)
    assert client.get("/downloads/.env").status_code == 404
