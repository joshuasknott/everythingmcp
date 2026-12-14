import socket, threading, time
import uvicorn
from starlette.middleware.base import BaseHTTPMiddleware
from everythingmcp.server import HitchServer, create_app
class LiveServer:
    def __init__(self,store,owner,origin=None,cimd_fetcher=None,observer=None,loop="auto",tls=None):
        self.socket=socket.socket()
        self.socket.bind(('127.0.0.1',0))
        self.base=('https' if tls else 'http')+'://127.0.0.1:'+str(self.socket.getsockname()[1])
        app=create_app(store,owner,origin or self.base,cimd_fetcher=cimd_fetcher)
        if observer:
            async def observe(request, call_next):
                response=await call_next(request)
                observer(request.method,request.url.path,response.status_code)
                return response
            app.add_middleware(BaseHTTPMiddleware,dispatch=observe)
        self.server=HitchServer(uvicorn.Config(app,access_log=False,log_level='error',proxy_headers=False,loop=loop,**(tls or {})))
        self.thread=threading.Thread(target=self.server.run,kwargs={'sockets':[self.socket]},daemon=True)
        self.thread.start()
        deadline=time.monotonic()+5
        while not self.server.started and time.monotonic()<deadline: time.sleep(.02)
        if not self.server.started: raise RuntimeError('Test server did not start')
    def close(self):
        self.server.should_exit=True
        self.thread.join(10)
        if self.thread.is_alive():
            raise RuntimeError('Test server failed to release the broker')
        self.socket.close()
