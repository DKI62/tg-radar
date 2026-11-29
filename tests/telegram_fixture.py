"""Explicitly synthetic, offline Telegram API fixture. Never packaged with the app."""
from datetime import datetime, timezone
from types import SimpleNamespace as NS


class SessionPasswordNeededError(Exception): pass


class MemoryVault:
    def __init__(self): self.value={}
    def read(self): return dict(self.value)
    def write(self,value): self.value=dict(value)
    def clear(self): self.value={}


def message(id,text='',group=None,photo=False,forward=False):
    return NS(id=id,message=text,date=datetime.now(timezone.utc),edit_date=None,grouped_id=group,
              media=type('MessageMediaPhoto',(),{})() if photo else None,
              fwd_from=NS(date=datetime.now(timezone.utc),channel_post=7,post_author='Fixture author') if forward else None,
              noforwards=False,action=None,ttl_period=None)


class FakeClient:
    def __init__(self,secret,messages=None):
        self.authorized=bool(secret.get('session'));self.connected=False
        self.messages=messages if messages is not None else []
        self.session=NS(save=lambda:'offline-session-placeholder')
    def is_connected(self):return self.connected
    async def connect(self):self.connected=True
    async def disconnect(self):self.connected=False
    async def is_user_authorized(self):return self.authorized
    async def get_me(self):return NS(first_name='Offline fixture',username='offline_fixture')
    async def send_code_request(self,phone):return NS(phone_code_hash='offline-hash')
    async def sign_in(self,**kwargs):
        if 'code' in kwargs:raise SessionPasswordNeededError()
        self.authorized=True
    async def log_out(self):self.authorized=False
    async def iter_dialogs(self):
        yield NS(entity=NS(id=123,title='Offline Dev Channel',username='offline_dev_fixture',access_hash=456,broadcast=True,left=False))
        yield NS(entity=NS(id=999,title='Private group',broadcast=False))
    async def iter_messages(self,peer,limit=100,**kw):
        values=[m for m in self.messages if m.id>kw.get('min_id',0) and (not kw.get('max_id') or m.id<kw['max_id']) and (not kw.get('offset_date') or m.date>kw['offset_date'])]
        for m in sorted(values,key=lambda m:m.id,reverse=not kw.get('reverse',False))[:limit]:yield m
