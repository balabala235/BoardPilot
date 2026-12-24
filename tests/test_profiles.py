import unittest,tempfile,json
from pathlib import Path
from backend.providers import Registry,validate
class Profiles(unittest.TestCase):
 def setUp(self):
    d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup)
    self.r=Registry(Path(d.name)/'p')
    self.v=dict(provider='OpenAI',base='https://example.org',model='demo',name='demo',key='fake-test-value')
 def test_memory(self):
    self.r.update('save',self.v)
    self.assertNotIn(self.v['key'],str(self.r.public())+self.r.path.read_text())
    self.assertFalse(Registry(self.r.path).current()[1])
 def test_switch(self):
    self.r.update('save',self.v)
    i=self.r.state['default']
    self.r.update('save',dict(self.v,id=i,key='',base='https://example.com'))
    self.assertFalse(self.r.current()[1])
    self.r.update('delete',dict(id=i))
    self.assertFalse(self.r.state['items'])
 def test_url(self):
    for url in ['http://example.org','https://a@b','https://a?key=a']:
        with self.assertRaises(ValueError):validate(url)
 def test_remember(self):
    self.r.update('save',dict(self.v,remember=True))
    self.assertNotIn(self.v['key'],self.r.path.read_text())
    if self.r.public()['items'][0]['remember']:self.assertEqual(Registry(self.r.path).current()[1],self.v['key'])

