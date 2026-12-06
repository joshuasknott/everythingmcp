import socket, threading, time
import uvicorn
from everythingmcp.server import create_app
class LiveServer:
    def __init__(self,store,owner,origin=None,cimd_fetcher=None):
        self.socket=socket.socket()
        self.socket.bind(('127.0.0.1',0))
        self.base='http://127.0.0.1:'+str(self.socket.getsockname()[1])
        self.server=uvicorn.Server(uvicorn.Config(create_app(store,owner,origin or self.base,cimd_fetcher=cimd_fetcher),access_log=False,log_level='error',proxy_headers=False))
        self.thread=threading.Thread(target=self.server.run,kwargs={'sockets':[self.socket]},daemon=True)
        self.thread.start()
        deadline=time.monotonic()+5
        while not self.server.started and time.monotonic()<deadline: time.sleep(.02)
        if not self.server.started: raise RuntimeError('Test server did not start')
    def close(self):
        self.server.should_exit=True
        self.thread.join(5)
        self.socket.close()
