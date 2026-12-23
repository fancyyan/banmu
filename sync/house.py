"""Paired TV link. No web browser, ADB, plaintext PIN or LAN proxy for normal use."""
import hashlib, socket, settings
import base64,json,re,secrets,ssl
import urllib3
from apple import keyring
from remote import Error

SERVICE=settings.LABEL+".television"
HEX=re.compile('[a-f0-9]{64}')

class House:
    def __init__(self,host,fingerprint,token):
        if not HEX.fullmatch(fingerprint) or not HEX.fullmatch(token):
            raise Error("无有效配对记录")
        host=settings.lan(host)
        self.addr=host
        self.token=token
        # Trust the exact self-signed TV certificate observed on its pairing screen.
        self.http=urllib3.HTTPSConnectionPool(host,port=8768,assert_fingerprint=fingerprint,
            cert_reqs=ssl.CERT_NONE,ssl_minimum_version=ssl.TLSVersion.TLSv1_2,
            timeout=urllib3.Timeout(connect=3.5,read=8),retries=False)
    def req(self,path,body=None,pin=None):
        headers={'Host':self.addr+':8768','Connection':'close','Accept-Encoding':'identity'}
        if pin:headers['X-Pair']=pin
        elif path!='/identity':headers['Authorization']='Bearer '+self.token
        if isinstance(body,str):body=body.encode('ascii')
        if body is not None:
            headers['Content-Length']=str(len(body))
            headers['Content-Type']='application/octet-stream'
        r=self.http.urlopen("GET" if body is None else "POST",path,body=body,headers=headers,
                            retries=False,redirect=False,preload_content=False)
        try:
            data=r.read(65537,decode_content=False)
            if r.status!=200 or len(data)>65536:raise Error("电视未接受请求 "+str(r.status))
            obj=json.loads(data)
            if path!='/identity' and not obj.get('ok'):raise Error("伴幕未执行指令")
            return obj
        finally:
            r.close()
            r.release_conn()
    def __call__(self,command):
        return self.req('/srt' if isinstance(command,bytes) else '/control',command)
    def panel(self,data):
        info=dict(data)
        info["files"]=list(info.get("files",[]))[:100]
        while True:
            encoded=base64.b64encode(json.dumps(info,ensure_ascii=False,separators=(',',':')).encode()).decode('ascii')
            if len(encoded)+6<=32768:break
            if not info["files"]:raise Error('面板内容太长')
            info['files'].pop()
        return self('panel:'+encoded)
    def close(self):self.http.close()

def fingerprint(host):
    """Read only the presented certificate. No headers, PINs or tokens here."""
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    ctx.check_hostname=False
    ctx.verify_mode=ssl.CERT_NONE
    with socket.create_connection((settings.lan(host),8768),timeout=5) as sock:
        with ctx.wrap_socket(sock) as tls:
            return hashlib.sha256(tls.getpeercert(binary_form=True)).hexdigest()


def enrolled(host):
    fp=settings.load()['fingerprint']
    if not HEX.fullmatch(fp):raise Error('需配对')
    token=keyring().get_password(SERVICE,fp)
    if not token:raise Error('需配对')
    return House(host,fp,token)

def enroll(host,fp,code):
    if not HEX.fullmatch(fp):
        raise Error("电视配对资料无效")
    # Store the new token before registering, so a lost response is recoverable.
    k=keyring()
    prior=k.get_password(SERVICE,fp)
    tok=prior or secrets.token_hex(32)
    h=House(host,fp,tok)
    try:
        info=h.req('/identity')
        if info['fingerprint']!=fp:raise Error("电视指纹不匹配")
        if not info['paired']:
            if not code or not re.fullmatch('[0-9]{8}',code):raise Error('需要电视上的 8 位配对码')
            tok=secrets.token_hex(32)
            k.set_password(SERVICE,fp,tok)
            h.token=tok
            h.req('/pair',tok,code)
        elif not prior:raise Error('电视已配对，但本机钥匙串没有对应记录。请在电视端解除旧配对，再运行 setup')
        state=h('status')
        if not state.get('auto'):raise Error('未开启自动跟随')
        print('电视证书已核对，配对记录及命令通道验证通过。')
    finally:h.close()
