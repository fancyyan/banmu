"""Offline checks of the generated graph and the TV's actual command parser.

This deliberately substitutes text for audio and simulated responses for Apple
and TV services. Import, microphone and transcription need a physical iPhone.
"""
import plistlib
import re
import unittest
from urllib.parse import unquote

from make_shortcut import Recipe, PREFIX, DURATION

CLIP = object()
WORDS = "A yellow kite travelled down the winding river before sunset."
TAG = "a1c2e3f456789012"


class Preview:
    def __init__(self, host="192.168.8.14", code="01425376", token=TAG,
                 words=WORDS, delay=3, movie="unavailable", result="matched", answers=(), expected=None,
                 preflight=None):
        self.options=[host, code]
        self.expected=expected or self.options
        self.prompts=[]
        self.preflight=preflight or {}
        self.answers=iter(answers)
        self.variables={}
        self.token, self.words, self.delay = token, words, delay
        self.movie, self.result = movie, result
        self.calls, self.audio, self.values, self.results = [],0,{},[]
        self.waited=0
        self.recipe = plistlib.loads(plistlib.dumps(Recipe().build()))
        self.dates=iter([240,240+delay])

    def lookup(self, param):
        if isinstance(param,str):
            return param
        data=param["Value"]
        if param["WFSerializationType"]=="WFTextTokenAttachment":
            return self.values[data["OutputUUID"]]
        txt=data["string"]
        for k,v in sorted(data["attachmentsByRange"].items(), key=lambda kv:int(kv[0].split(",")[0][1:]), reverse=True):
            pos=int(k.split(",")[0][1:])
            assert txt[pos]=="\uFFFC"
            part=(self.variables[v["VariableName"]] if v["Type"]=="Variable"
                  else self.values[v["OutputUUID"]])
            assert part is not CLIP
            txt=txt[:pos]+str(part)+txt[pos+1:]
        return txt

    def evaluate(self):
        skip=0
        actions=self.recipe["WFWorkflowActions"]
        i=-1
        while i+1<len(actions):
            i+=1
            a=actions[i]
            name=a["WFWorkflowActionIdentifier"].removeprefix(PREFIX)
            p=a["WFWorkflowActionParameters"]
            take=lambda key:self.lookup(p[key])
            if name=="conditional":
                if p["WFControlFlowMode"]==2:
                    skip=0
                else:
                    value=self.lookup(p["WFInput"]["Variable"])
                    assert p["WFCondition"] in (4, 5)
                    skip=(value==p["WFConditionalActionString"])!=(p["WFCondition"]==4)
                continue
            if skip: continue
            if name=="exit": return
            if name=="comment": continue
            if name=="repeat.count":
                if p["WFControlFlowMode"]==0:
                    start=i
                    remaining=p["WFRepeatCount"]
                    assert 0 < remaining <= 30
                else:
                    remaining-=1
                    if remaining: i=start
                continue
            if name=="delay":
                self.waited+=p["WFDelayTime"]
                continue
            if name=="gettext":
                out=self.options[i] if i<2 else take("WFTextActionText")
            elif name=="ask":
                assert p["WFInputType"]=="Text"
                self.prompts.append(p["WFAskActionPrompt"])
                out=next(self.answers, "")
            elif name=="setvariable":
                self.variables[p["WFVariableName"]]=take("WFInput")
                continue
            elif name=="text.match":
                out=re.search(p["WFMatchTextPattern"].replace(r"\z",r"\Z"),str(take("text")))
            elif name=="text.replace":
                out=re.sub(p["WFReplaceTextFind"].replace(r"\z",r"\Z"),p["WFReplaceTextReplace"],take("WFInput"))
            elif name=="getvalueforkey": out=take("WFInput").get(p["WFDictionaryKey"],"")
            elif name=="recordaudio":
                assert p["WFRecordingTimeInterval"]["Value"]==dict(Magnitude=str(DURATION),Unit="sec")
                assert p["WFRecordingStart"]=="Immediately" and p["WFRecordingEnd"]=="After Time"
                self.audio+=1
                out=CLIP
            elif name=="com.apple.ShortcutsActions.TranscribeAudioAction":
                assert take("audioFile") is CLIP
                out=self.words
            elif name=="date": out=next(self.dates)
            elif name=="gettimebetweendates": out=int(take("WFInput"))-int(take("WFTimeUntilFromDate"))
            elif name=="math": out=int(take("WFInput"))+int(p["WFMathOperand"])
            elif name=="round": out=round(take("WFInput"))
            elif name=="downloadurl":
                assert p["WFHTTPMethod"]=="POST" and p["WFHTTPBodyType"]=="File"
                assert take("WFURL")==f"http://{self.expected[0]}:8765/control"
                items=p["WFHTTPHeaders"]["Value"]["WFDictionaryFieldValueItems"]
                headers={self.lookup(x["WFKey"]):self.lookup(x["WFValue"]) for x in items}
                assert headers=={"X-Pair":self.expected[1],"Content-Type":"text/plain"}
                body=take("WFRequestVariable")
                assert isinstance(body,str) and len(body.encode("ascii"))<=1024
                self.calls.append(body)
                state="idle"
                if len(self.calls)>=3:
                    state=self.result(self.waited) if callable(self.result) else self.result
                out=dict(ok=True,direct=True,online=True,paused=False,loaded=True,playing=True,
                         canListen=bool(self.token),listenId=self.token,sync="模拟同步状态",
                         message="字幕时间 00:13:29 字号 22 距底部 10%",movieReview=self.movie,
                         speechState=state)
                if len(self.calls)==1: out.update(self.preflight)
            elif name=="showresult":
                self.results.append(take("Text"))
                continue
            else: raise AssertionError(name)
            if "UUID" in p:self.values[p["UUID"]]=out


class ShortcutTest(unittest.TestCase):
    def test_recipe(self):
        p=Preview()
        self.assertEqual(len(p.recipe["WFWorkflowImportQuestions"]),2)
        self.assertNotIn("is.workflow.actions.text.match",str(p.recipe))
        self.assertTrue(all(v not in str(p.recipe) for v in p.options))
        p.evaluate()
        self.assertEqual(p.audio,1)
        self.assertEqual(len(p.calls),3)
        self.assertEqual(p.calls[::2],["status","status"])
        self.assertEqual(unquote(p.calls[1]),"speech:"+TAG+":15000:"+WORDS[:-1])
        self.assertIn("已匹配",p.results[0])

    def test_paste_remote_url_without_prompt(self):
        for raw in (" \nhttp://192.168.8.14:8765/ ", "192。168。8。14：8765", "192.168.8.14/",
                    "http://192.168.8.14", "192.168.8.14", "192.168.8.14\u200B", "\u200E192.168.8.14\u202C"):
            p=Preview(host=raw, code=" 0142 5376 ", expected=("192.168.8.14","01425376"))
            p.evaluate()
            self.assertEqual(p.prompts,[])
            self.assertEqual(p.audio,1)

    def test_ask_once_for_each_missing_field(self):
        for host,code,answers in (
            ("","",["http://192.168.8.14:8765/","0142 5376"]),
            ("unusable","01425376",["192.168.8.14"]),
            ("192.168.8.14","",["01425376"]),
        ):
            p=Preview(host=host,code=code,answers=answers,expected=("192.168.8.14","01425376"))
            p.evaluate()
            self.assertEqual(len(p.prompts),len(answers))
            self.assertEqual(p.audio,1)

    def test_no_submission_to_arbitrary_destination(self):
        for wrong in ("BanmuOK","http://192.168.8.14:8000", "http://192.168.8.14:8765/redirect",
                      "http://192.168.8.14@outside.example/", "192.168.8.14\nX: 1", "8.8.8.8"):
            p=Preview(host=wrong,answers=[wrong])
            p.evaluate()
            self.assertEqual(len(p.prompts),1)
            self.assertEqual(p.calls,[])
            self.assertEqual(p.audio,0)

    def test_no_record_when_unready(self):
        for opts in ({"token":""},{"movie":"checking"},{"code":"12345"},{"host":"example.org"},
                     {"host":"10.1.2.256"},{"host":"192.168.0.1@invalid.example"}):
            p=Preview(**opts); p.evaluate()
            self.assertEqual(p.audio,0)
            self.assertFalse(any(x!="status" for x in p.calls))

    def test_no_bad_transcript_or_slow_submission(self):
        for words,delay in (("",3),("只有中文",1),("Too short.",1),("z "*150,1),(WORDS,30)):
            p=Preview(words=words,delay=delay); p.evaluate()
            self.assertEqual(p.calls,["status"])

    def test_playback_errors_never_show_stale_display_notes(self):
        for fields,reason in [
            (dict(paused=True,playing=False),"正片已暂停"),
            (dict(playing=0,sync="等待 HBO Max 正片"),"等待 HBO Max 正片"),
            (dict(loaded=False,playing=False),"中文字幕还没载入"),
            (dict(online="否"),"还没连上"),
            (dict(direct=False),"启用伴幕直连"),
            (dict(movieReview="checking"),"正在自动校时"),
            (dict(speechState="checking"),"正在匹配上次收音"),
            (dict(listenId="bad-id",canListen=True),"还没就绪"),
            (dict(listenId=TAG,canListen=False),"暂时无法收音"),
            (dict(sync="请打开伴幕搜索或选择本地字幕"),"选择本地字幕")
        ]:
            with self.subTest(fields=fields):
                p=Preview(token="",preflight=fields)
                p.evaluate()
                self.assertEqual((p.audio,p.calls),(0,["status"]))
                self.assertIn(reason,p.results[0])
                self.assertNotIn("字号",p.results[0])
                self.assertNotIn("配对",p.results[0])

    def test_real_error_message_has_priority(self):
        for no in (False,"false","0","否"):
            p=Preview(preflight=dict(ok=no, message="配对码错误", playing=False))
            p.evaluate()
            self.assertIn("配对码错误",p.results[0])
            self.assertEqual((p.audio,p.calls),(0,["status"]))

    def test_limits_and_result(self):
        p=Preview(words="We're catching the autumn train...\nMeet us by the station!",result="failed")
        p.evaluate()
        self.assertEqual(p.audio,1)
        self.assertIn("电视已收到英文",p.results[0])
        self.assertIn("模拟同步状态",p.results[0])
        self.assertIn("保留",p.results[0])
        self.assertEqual(unquote(p.calls[1]).split(":")[-1],"We're catching the autumn train Meet us by the station")

    def test_pending_then_terminal_or_timeout_does_not_resubmit(self):
        for state,secs,expected in (("failed",24,"已收到英文"), ("matched",39,"已匹配"),
                                    ("checking",60,"尚未确认结果"), ("cancelled",6,"已中止")):
            with self.subTest(state=state):
                p=Preview(result=lambda t: "checking" if t<secs else state)
                p.evaluate()
                self.assertEqual((p.waited,p.audio),(secs,1))
                self.assertEqual(sum(c.startswith("speech:") for c in p.calls),1)
                self.assertEqual(p.calls[2:],["status"]*(secs//3))
                self.assertIn(expected,p.results[0])

if __name__=="__main__":unittest.main()
