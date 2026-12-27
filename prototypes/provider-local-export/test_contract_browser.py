"""Cloud Chromium smoke with synthetic provider archive (not VGNA game data)."""
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib, json, os, zipfile
from playwright.sync_api import sync_playwright,expect
HTML=Path(__file__).with_name('provider-export-inbox.html')
def main():
 with TemporaryDirectory() as d,sync_playwright() as p:
  path=Path(d)/'provider.zip';raw={'match.0.vgr':b'a','match.1.vgr':b'b','replayManifest-match.txt':b'm'}
  m={'format':'vgr-local-export-v1','sealed':True,'files':[{'name':n,'size':len(b),'sha256':hashlib.sha256(b).hexdigest()} for n,b in raw.items()]}
  with zipfile.ZipFile(path,'w',compression=zipfile.ZIP_STORED) as z:
   for n,b in raw.items(): z.writestr(n,b)
   z.writestr('vgr-export-v1.json',json.dumps(m))
  original=path.read_bytes()
  with p.chromium.launch(executable_path=os.environ.get('CHROMIUM_EXECUTABLE'),args=['--no-sandbox']) as b:
   c=b.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True,accept_downloads=True)
   page=c.new_page();external=[];errors=[]
   page.on('request',lambda r:external.append(r.url) if r.url.startswith(('http:','https:')) else None)
   page.on('pageerror',lambda e:errors.append(str(e)))
   page.goto(HTML.as_uri());expect(page.locator('#status')).to_contain_text('준비 완료')
   def pick():
    page.locator('#files').set_input_files(str(path));page.locator('#import').click()
   pick();expect(page.locator('#status')).to_contain_text('저장 1건');expect(page.locator('#queue')).to_contain_text('생산자 종료 선언: 예, 미인증')
   print('PASS selected single ZIP, SHA-verified manifest contract, explicit untrusted declaration')
   page.reload();expect(page.locator('#queue .card')).to_have_count(1)
   print('PASS original ZIP and metadata retained on reload')
   pick();expect(page.locator('#status')).to_contain_text('동일 스냅샷 1건');expect(page.locator('#queue .card')).to_have_count(1)
   print('PASS identical source archive deduplicated')
   with page.expect_download() as dl:page.get_by_text('원본 ZIP 내려받기').click()
   assert dl.value.path().read_bytes()==original
   print('PASS byte-exact original provider ZIP download')
   assert not external and not errors,(external,errors)
   print('PASS no external HTTP/page errors')
if __name__=='__main__':main()
