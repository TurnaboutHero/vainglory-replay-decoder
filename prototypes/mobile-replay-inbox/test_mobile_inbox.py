"""Desktop Chromium mobile-emulated viewport; synthetic files only."""
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import zipfile
from playwright.sync_api import sync_playwright, expect

HTML=Path(__file__).with_name("mobile-replay-inbox.html")
def file(name, data): return {"name":name,"mimeType":"application/octet-stream","buffer":data}
def run():
    with TemporaryDirectory() as profile, sync_playwright() as pw:
        ctx=pw.chromium.launch_persistent_context(profile,headless=True,executable_path=os.environ.get("CHROMIUM_EXECUTABLE"),args=["--no-sandbox"],viewport={"width":390,"height":844},is_mobile=True,has_touch=True,accept_downloads=True)
        page=ctx.pages[0]
        errors=[]; external=[]
        page.on("pageerror",lambda err:errors.append(str(err)))
        page.on("request",lambda r: external.append(r.url) if r.url.startswith(("http:","https:")) else None)
        page.goto(HTML.as_uri())
        expect(page.locator("#status")).to_contain_text("준비 완료")
        print("PASS 1: local file launches at 390 CSS px without network")
        def choose(files):
            page.locator("#files").set_input_files(files)
            page.locator("#import").click()
        raw=[file("test.0.vgr",b"alpha"),file("test.1.vgr",b"beta"),file("replayManifest-test.txt",b"manifest")]
        choose(raw)
        expect(page.locator("#status")).to_contain_text("저장 1건")
        expect(page.locator("#queue")).to_contain_text("2개 · 번호 연속 · 매니페스트 있음")
        print("PASS 2: contiguous family and exact manifest saved")
        page.reload()
        expect(page.locator("#queue")).to_contain_text("test")
        print("PASS 3: persisted through reload")
        choose(list(reversed(raw)))
        expect(page.locator("#status")).to_contain_text("동일 스냅샷 1건")
        expect(page.locator("#queue .card")).to_have_count(1)
        print("PASS 4: reversed selection deduplicated")
        choose([file("gap.0.vgr",b"a"),file("gap.2.vgr",b"b")])
        expect(page.locator("#status")).to_contain_text("번호 누락 1건")
        expect(page.locator("#queue")).to_contain_text("번호 누락: 불완전")
        print("PASS 5: incomplete snapshot preserved and labelled")
        choose([file("test.0.vgr",b"new"),file("test.1.vgr",b"beta")])
        expect(page.locator("#status")).to_contain_text("저장 1건")
        expect(page.locator("#queue .card")).to_have_count(3)
        print("PASS 6: same-name changed recording stays distinct")
        choose([file("bad.0.vgr",b"")])
        expect(page.locator("#status")).to_contain_text("보관 실패")
        choose([file("test.0.vgr",b"x"),file("replayManifest-unrelated.txt",b"x")])
        expect(page.locator("#status")).to_contain_text("보관 실패")
        expect(page.locator("#queue .card")).to_have_count(3)
        print("PASS 7: empty and unrelated manifest rejected atomically")
        choose([file("test.0.vgr",b"x"),file("test.0.vgr",b"y")])
        expect(page.locator("#status")).to_contain_text("보관 실패")
        print("PASS 8: conflicting duplicate filename rejected")
        row=page.locator("#queue .card").filter(has_text="매니페스트 있음")
        with page.expect_download() as d:
            row.get_by_text("원본 ZIP 내려받기").click()
        archive=d.value.path()
        with zipfile.ZipFile(archive) as z:
            assert z.testzip() is None
            assert set(z.namelist())=={f["name"] for f in raw}
            for f in raw: assert z.read(f["name"])==f["buffer"]
        print("PASS 9: ZIP exact original bytes and CRC")
        page.set_viewport_size({"width":320,"height":568})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        print("PASS 10: 320 CSS px no horizontal overflow")
        assert errors==[] and external==[],(errors,external)
        print("PASS 11: no page errors and zero external requests")
        ctx.close()
if __name__=="__main__": run()
