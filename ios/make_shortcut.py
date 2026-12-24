"""Generate a device-neutral Shortcuts recipe. No household settings at build time."""
from pathlib import Path
import argparse
import plistlib
from uuid import UUID, uuid5

NAME = "伴幕收音 3"
DURATION = 12
TRUE = r"(?i)^(?:true|yes|1|是|真)$"
FALSE = r"(?i)^(?:false|no|0|否|假)$"
PREFIX = "is.workflow.actions."
NAMESPACE = UUID("453ee579-0f67-45cd-b9f9-3bc34bd081f3")
OCTET = r"(?:25[0-5]|2[0-4][0-9]|1[0-9]{2}|[1-9]?[0-9])"
PRIVATE = rf"\A(?:10\.{OCTET}|192\.168|172\.(?:1[6-9]|2[0-9]|3[01]))\.{OCTET}\.{OCTET}\z"


def ref(value):
    return {"WFSerializationType": "WFTextTokenAttachment", "Value": value}


def text(*parts):
    body, links = "", {}
    for part in parts:
        if isinstance(part, str):
            body += part
        else:
            index = len(body.encode("utf-16-le"))//2
            links["{%d, 1}" % index] = part
            body += "\uFFFC"
    return {"WFSerializationType": "WFTextTokenString",
            "Value": {"string": body, "attachmentsByRange": links}}


def headers(code):
    rows = [("Content-Type", "text/plain"), ("X-Pair", code)]
    items = [dict(WFItemType=0, WFKey=text(key), WFValue=text(value)) for key, value in rows]
    return dict(WFSerializationType="WFDictionaryFieldValue",
                Value={"WFDictionaryFieldValueItems": items})


class Recipe:
    def __init__(self):
        self.actions = []
        self.questions = []

    def uid(self, label):
        return str(uuid5(NAMESPACE, f"{len(self.actions)}-{label}")).upper()

    def add(self, action, output=None, **params):
        ident = action if action.startswith("com.apple.") else PREFIX+action
        if output:
            params["UUID"] = self.uid(action)
        self.actions.append(dict(WFWorkflowActionIdentifier=ident, WFWorkflowActionParameters=params))
        if output:
            return dict(Type="ActionOutput", OutputUUID=params["UUID"], OutputName=output)

    def setup(self, prompt, label):
        self.questions.append(dict(ActionIndex=len(self.actions), Category="Parameter", DefaultValue="",
                                   ParameterKey="WFTextActionText", Text=prompt))
        return self.add("gettext",label,CustomOutputName=label,WFTextActionText="")

    def string(self, *parts):
        return self.add("gettext","Text", WFTextActionText=text(*parts))

    def post(self, payload):
        return self.add("downloadurl", "Contents of URL", WFURL=text("http://", self.host, ":8765/control"),
                        WFHTTPMethod="POST", Advanced=True, ShowHeaders=True, WFHTTPHeaders=headers(self.pin),
                        WFHTTPBodyType="File", WFRequestVariable=ref(payload))

    def field(self, data, key):
        return self.add("getvalueforkey", "Dictionary Value", WFInput=ref(data),
                        WFGetDictionaryValueType="Value", WFDictionaryKey=key)

    def match(self, value, pattern):
        # Compare scalar text directly, without relying on Shortcuts to
        # decide whether a collection of regular expression matches is empty.
        # Prefixing prevents user input equal to our success marker passing.
        insensitive=pattern.startswith("(?i)")
        body=pattern.removeprefix("(?i)").removeprefix(r"\A").removeprefix("^")
        body=body.removesuffix(r"\z").removesuffix("$").replace(r"\z","$")
        rule=("(?i)" if insensitive else "") + "^!(?:" + body + r")(?![\s\S])"
        checked=self.replace(self.string("!",value), rule, "BanmuOK")
        return self.string(checked)

    def replace(self, value, pattern, replacement):
        return self.add("text.replace", "Updated Text", WFInput=text(value), WFReplaceTextFind=pattern,
                        WFReplaceTextReplace=replacement, WFReplaceTextRegularExpression=True)

    def branch(self, item, exists=True):
        group=self.uid("if")
        self.add("conditional", GroupingIdentifier=group, WFControlFlowMode=0,
                 WFCondition=4 if exists else 5, WFConditionalActionString="BanmuOK",
                 WFInput={"Type":"Variable","Variable":ref(item)})
        return group

    def end(self, group):
        self.add("conditional", WFControlFlowMode=2, GroupingIdentifier=group)

    def stop_if(self, item, *message, exists=False):
        group=self.branch(item, exists)
        self.add("showresult", Text=text(*message))
        self.add("exit")
        self.end(group)

    def clean_host(self, value):
        # Accept just an IP or the exact root of the LAN remote. Keep the
        # destination and the port fixed even if the pasted URL is malformed.
        value=self.replace(value, r"^[\s\u00AD\u061C\u200B-\u200F\u202A-\u202E\u2060-\u206F\uFEFF]+|[\s\u00AD\u061C\u200B-\u200F\u202A-\u202E\u2060-\u206F\uFEFF]+$", "")
        value=self.replace(value, "[。．｡]", ".")
        value=self.replace(value, "：", ":")
        value=self.replace(value, r"(?i)^http://", "")
        return self.replace(value, r"(?::8765)?/$|:8765$", "")

    def clean_pin(self, value):
        # Treat as text so leading zeros survive both import and runtime entry.
        return self.replace(value, r"[\s\u00AD\u061C\u200B-\u200F\u202A-\u202E\u2060-\u206F\uFEFF]+", "")

    def setting(self, name, configured, clean, pattern, prompt, invalid):
        # A blank import answer is common. An explicit text variable handles
        # both control-flow branches without relying on implicit action input.
        value=clean(configured)
        self.add("setvariable", WFVariableName=name, WFInput=ref(value))
        group=self.branch(self.match(value, pattern), exists=False)
        answer=self.add("ask", "Provided Input", WFInputType="Text", WFAskActionPrompt=prompt,
                        WFAllowsMultilineText=False)
        self.add("setvariable", WFVariableName=name, WFInput=ref(clean(answer)))
        self.end(group)
        actual=self.string(dict(Type="Variable",VariableName=name))
        self.stop_if(self.match(actual, pattern), invalid)
        return actual

    def check_response(self, data):
        # For a successful status request, message is a cached display note
        # (e.g. the last font/seek change). Only show it on actual failure.
        failed=self.match(self.field(data,"ok"),FALSE)
        group=self.branch(failed)
        self.add("showresult",Text=text("电视未接受请求。", self.field(data,"message")))
        self.add("exit")
        self.end(group)

    def preflight(self):
        before=self.post(self.status)
        self.check_response(before)
        self.stop_if(self.match(self.field(before,"direct"),FALSE),
                     "请先在电视上启用伴幕直连。", exists=True)
        self.stop_if(self.match(self.field(before,"online"),FALSE),
                     "伴幕还没连上 Apple TV，请等连接恢复后再试。", exists=True)
        self.stop_if(self.match(self.field(before,"paused"),TRUE),
                     "正片已暂停。请先继续播放，听到英文对白时再点收音。", exists=True)
        self.stop_if(self.match(self.field(before,"movieReview"),r"^checking$"),
                     "电视正在自动校时，稍后仍有偏差再试。", exists=True)
        self.stop_if(self.match(self.field(before,"speechState"),r"^checking$"),
                     "电视正在匹配上次收音，请稍候。", exists=True)
        sync=self.field(before,"sync")
        self.stop_if(self.match(self.field(before,"loaded"),FALSE),
                     "中文字幕还没载入。", sync, exists=True)
        self.stop_if(self.match(self.field(before,"playing"),FALSE),
                     "字幕尚未跟随正片。请保持播放，等中文字幕开始变化再点收音。", sync, exists=True)
        token=self.field(before,"listenId")
        self.stop_if(self.match(token, r"\A[0-9a-f]{16}\z"),
                     "收音还没就绪。请保持正片播放，等伴幕识别当前字幕版本。", sync)
        self.stop_if(self.match(self.field(before,"canListen"),FALSE),
                     "电视暂时无法收音。", sync, exists=True)
        return token

    def build(self):
        host=self.setup("电视地址。粘贴手机上打开伴幕遥控时的网址，或填写电视的四段数字 IP。","电视地址原文")
        code=self.setup("在自己的手机上填入伴幕网页遥控的 8 位配对码。仅用于这次遥控会话。请勿分享填写后的指令。","配对码原文")
        self.add("comment", WFCommentActionText="每次点按仅录音 12 秒。使用 iPhone 的转写音频动作。只向配对电视提交短句，录音不上传到电视。请在可信家庭网络使用。最上面第一个文本是电视地址，第二个文本是网页配对码。运行中补填仅本次有效。")
        self.host=self.setting("电视地址", host, self.clean_host, PRIVATE,
                               "请输入电视 IP 或粘贴伴幕遥控网址。本次有效。",
                               "地址无效。请复制伴幕遥控页面的局域网网址，重新运行。")
        self.pin=self.setting("网页配对码", code, self.clean_pin, r"\A[0-9]{8}\z",
                              "输入伴幕的 8 位网页配对码，开头的 0 也要填。只在手机上输入。",
                              "需要 8 位数字。请用伴幕网页遥控的配对码。")
        self.status=self.string("status")
        token=self.preflight()
        # Timestamp the END of the fixed-length clip so iOS permission prompts
        # before starting the microphone cannot be counted as dialogue.
        clip=self.add("recordaudio", "Recorded Audio", WFRecordingStart="Immediately",
                      WFRecordingEnd="After Time", WFRecordingCompression="Normal",
                      WFRecordingTimeInterval={"WFSerializationType":"WFQuantityFieldValue",
                                               "Value":{"Magnitude":str(DURATION),"Unit":"sec"}})
        end=self.add("date", "Date", WFDateActionMode="Current Date")
        transcript=self.add("com.apple.ShortcutsActions.TranscribeAudioAction", "Transcribed Audio",
                            AppIntentDescriptor=dict(TeamIdentifier="0000000000",BundleIdentifier="com.apple.ShortcutsActions",
                                                     Name="ShortcutsActions",AppIntentIdentifier="TranscribeAudioAction"),
                            audioFile=ref(clip))
        plain=self.replace(transcript, "[’‘]", "'")
        plain=self.replace(plain, "[^A-Za-z0-9']+", " ")
        plain=self.replace(plain, r"^ +| +$", "")
        self.stop_if(self.match(plain, r"\A(?=.{10,300}\z)(?:[A-Za-z0-9']+ ){7,95}[A-Za-z0-9']+\z"),
                     "没有得到足够的英文。请靠近音箱，在连续说话时点按。字幕时间未改。")
        encoded=self.replace(plain, " ", "%20")
        now=self.add("date", "Date", WFDateActionMode="Current Date")
        extra=self.add("gettimebetweendates","Time Between Dates", WFTimeUntilFromDate=text(end),
                       WFInput=text(now), WFTimeUntilUnit="Seconds")
        seconds=self.add("math","Calculation Result",WFInput=ref(extra), WFMathOperand=str(DURATION))
        rounded=self.add("round","Rounded Number",WFInput=ref(seconds),WFRoundTo="Ones Place",WFRoundMode="Normal")
        self.stop_if(self.match(rounded,r"\A(?:1[2-9]|2[0-9]|3[0-4])\z"), "转写用时过长，请重新听一段对白。")
        payload=self.string("speech:", token, ":", rounded, "000:", encoded)
        sent=self.post(payload)
        self.check_response(sent)
        # Do not replay a submission. Poll status alone for the background result.
        group=self.uid("loop")
        # A reference lookup has a 35 second budget and an in-flight file
        # request may finish later. Keep polling, never record another clip.
        self.add("repeat.count",GroupingIdentifier=group,WFControlFlowMode=0,WFRepeatCount=20)
        self.add("delay",WFDelayTime=3)
        update=self.post(self.status)
        self.check_response(update)
        state=self.field(update,"speechState")
        detail=self.field(update,"sync")
        self.stop_if(self.match(state,r"^matched$"), "已匹配对白。", detail,exists=True)
        self.stop_if(self.match(state,r"^failed$"),
                     "电视已收到英文，但没有可靠匹配。保留原来的校时。\n", detail,exists=True)
        self.stop_if(self.match(state,r"^(?:cancelled|idle)$"),
                     "这次校时已中止。请保持正片连续播放，收音和匹配期间不要拖进度或微调。",exists=True)
        self.add("repeat.count",GroupingIdentifier=group,WFControlFlowMode=2)
        self.add("showresult",Text=text("等了约 1 分钟，尚未确认结果。请在伴幕遥控里查看状态，无需重新配对。"))
        return dict(WFWorkflowName=NAME,WFWorkflowClientVersion="4018.0.4",
                    WFWorkflowMinimumClientVersion=900,WFWorkflowMinimumClientVersionString="900",
                    WFWorkflowTypes=[],WFQuickActionSurfaces=[],WFWorkflowHasShortcutInputVariables=False,
                    WFWorkflowInputContentItemClasses=[],WFWorkflowOutputContentItemClasses=[],
                    WFWorkflowImportQuestions=self.questions,WFWorkflowActions=self.actions,
                    WFWorkflowIcon=dict(WFWorkflowIconStartColor=946986751,WFWorkflowIconGlyphNumber=61699))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    dest=parser.parse_args().output
    with dest.open("xb") as f:
        plistlib.dump(Recipe().build(),f,fmt=plistlib.FMT_BINARY,sort_keys=False)
