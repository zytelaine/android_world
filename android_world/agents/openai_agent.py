import os
import time
import subprocess
import re
import base64
from typing import Optional
import httpx
from openai import OpenAI
from android_world.agents import base_agent

# 判断是否使用 OpenRouter
use_openrouter = os.environ.get("OPENROUTER_API_KEY") is not None

if use_openrouter:
    # 使用 OpenRouter 接入
    api_key = os.environ.get("OPENROUTER_API_KEY")
    base_url = "https://openrouter.ai/api/v1"
    model_name = "openai/gpt-4o"
    extra_headers = {
        "HTTP-Referer": "https://openai.agent.test.local",  # 可自定义
        "X-Title": "AndroidWorld Runner",
    }
else:
    # 默认使用 OpenAI 官方
    api_key = os.environ.get("OPENAI_API_KEY")
    base_url = None
    model_name = "gpt-4o"
    extra_headers = {}

# 设置代理（如果需要）
transport = httpx.HTTPTransport(proxy="socks5h://127.0.0.1:7897")
httpx_client = httpx.Client(transport=transport)

client = OpenAI(
    api_key=api_key,
    base_url=base_url,
    http_client=httpx_client
)


class OpenAIAgent(base_agent.EnvironmentInteractingAgent):
    def __init__(self, env):
        super().__init__(env)
        self.env = env
        self._start_screen_recording()

    def _start_screen_recording(self):
        subprocess.Popen(["adb", "shell", "screenrecord", "/android_world/androidworld_run.mp4"])

    def step(self, task_goal: str):
        screenshot_path = "/tmp/aw_screen.png"
        subprocess.run(["adb", "exec-out", "screencap", "-p"], stdout=open(screenshot_path, "wb"))

        with open(screenshot_path, "rb") as f:
            image_data = f.read()
        base64_image = base64.b64encode(image_data).decode("utf-8")

        prompt = f"""You are asked to complete the following task: {task_goal}

Imagine that you are imitating humans operating an Android device for a task step by step.
At each stage, you can see the Android screen like humans by a screenshot.
You need to decide on the next action to take.
You can tap on an element, long-press an element, swipe, input text, open an app,
or use the keyboard enter, home, or back key.
One next step means one operation from these actions.
For typing, you can directly use input_text. You should not attempt to submit forms or create accounts.
Terminate only when the task is complete or cannot proceed.

Please output your response in the following format:
Reason: (brief reasoning for action)
Action: JSON with one of the following formats:
- {{"action_type": "click", "x": 100, "y": 200}}
- {{"action_type": "input_text", "text": "hello"}}
- {{"action_type": "navigate_home"}}
- {{"action_type": "navigate_back"}}
- {{"action_type": "swipe", "x1": 300, "y1": 1000, "x2": 300, "y2": 300}}
- {{"action_type": "open_app", "app_name": "Settings"}}

Think carefully about the screen before deciding the action.
如果任务目标是“替换文本”，请先全选并清除原有内容，然后再输入新的文本。
如果界面中未找到目标控件，可尝试滑动屏幕以查看更多内容。
当前你已经打开了系统设置页面，请不要重复打开，直接查找并点击“显示”、“Display”或“Brightness”设置项。
如果你执行了搜索（input_text），请记得点击搜索结果或按下回车（模拟点击第一个搜索结果）。
One next step means one operation from these actions.
For typing, you should first tap the text box, then use input_text.
You must ensure that all steps are completed. The task is only successful if:
The app is launched;
A new chat is started;
The recipient phone number is entered;
The message is typed;
The send button is clicked.
Do not stop after entering the phone number.
如果任务目标是“拍照”或“打开相机”，请查找或启动 Camera 应用。你可以点击图标，也可以使用 open_app 动作，app_name 为 "Camera"。
"""

        try:
            response = client.chat.completions.create(
                model=model_name,
                messages=[
                    {"role": "system", "content": "You are a GUI automation agent for Android."},
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{base64_image}"}}
                        ]
                    }
                ],
                temperature=0.2,
                max_tokens=1024,
                extra_headers=extra_headers
            )
        except Exception as e:
            print("[ERROR] 模型调用失败：", str(e))
            return StepOutput(done=True, info={"reason": "error", "action": {}})

        text = response.choices[0].message.content
        print("[模型输出]\n", text)
        reason = self._extract_reason(text)
        action = self._extract_action(text)

        if action:
            if action.get("action_type") == "input_text":
                subprocess.run(["adb", "shell", "input", "keyevent", "122"])
            self._execute_action(action)

        done_flag = action.get("action_type") == "input_text" if action else False
        return StepOutput(done=done_flag, info={"reason": reason, "action": action})

    def _extract_reason(self, text: str) -> str:
        match = re.search(r"Reason[:：]\s*(.*?)\n", text, re.DOTALL)
        return match.group(1).strip() if match else ""

    def _extract_action(self, text: str) -> Optional[dict]:
        cleaned_text = re.sub(r"```json|```", "", text)
        matches = re.findall(r"\{.*?\}", cleaned_text, re.DOTALL)
        for match in matches:
            try:
                return eval(match)
            except:
                continue
        return None

    def _execute_action(self, action: dict):
        SCREENSHOT_RESOLUTION = (720, 1600)
        DEVICE_RESOLUTION = (1080, 1920)
        scale_x = DEVICE_RESOLUTION[0] / SCREENSHOT_RESOLUTION[0]
        scale_y = DEVICE_RESOLUTION[1] / SCREENSHOT_RESOLUTION[1]

        t = action.get("action_type", "").lower()
        if t == "click":
            x, y = action.get("x"), action.get("y")
            if x is not None and y is not None:
                scaled_x = int(x * scale_x)
                scaled_y = int(y * scale_y)
                subprocess.run(["adb", "shell", "input", "tap", str(scaled_x), str(scaled_y)])
        elif t == "input_text":
            text = action.get("text")
            if text:
                subprocess.run(["adb", "shell", "input", "tap", "200", "1400"])
                time.sleep(1)
                subprocess.run(["adb", "shell", "input", "text", text])
                time.sleep(1)
                subprocess.run(["adb", "shell", "input", "keyevent", "66"])
        elif t == "navigate_home":
            subprocess.run(["adb", "shell", "input", "keyevent", "3"])
        elif t == "navigate_back":
            subprocess.run(["adb", "shell", "input", "keyevent", "4"])
        elif t == "open_app":
            app_name = action.get("app_name", "").lower()
            if "settings" in app_name:
                subprocess.run(["adb", "shell", "am", "start", "-a", "android.settings.SETTINGS"])
            elif "markor" in app_name:
                subprocess.run(["adb", "shell", "monkey", "-p", "net.gsantner.markor", "-c","android.intent.category.LAUNCHER", "1"])
            elif "sms" in app_name or "messenger" in app_name:
                subprocess.run(["adb", "shell", "am", "start", "-n", "com.google.android.apps.messaging/.ui.ConversationListActivity"])
            elif "camera" in app_name:
                subprocess.run(["adb", "shell", "monkey", "-p", "com.android.camera2", "-c","android.intent.category.LAUNCHER", "1"])
            else:
                print("[跳过] 未知 app:", app_name)
        elif t == "select_all":
            subprocess.run(["adb", "shell", "input", "keyevent", "278"])
            subprocess.run(["adb", "shell", "input", "keyevent", "29", "--longpress"])
        elif t == "delete":
            subprocess.run(["adb", "shell", "input", "keyevent", "KEYCODE_DEL"])
        elif t == "swipe":
            x1 = action.get("x1")
            y1 = action.get("y1")
            x2 = action.get("x2")
            y2 = action.get("y2")
            if all(v is not None for v in [x1, y1, x2, y2]):
                subprocess.run(["adb", "shell", "input", "swipe", str(x1), str(y1), str(x2), str(y2)])
        else:
            print("[跳过] 不支持的动作类型：", t)


class StepOutput:
    def __init__(self, done: bool, info: dict):
        self.done = done
        self.info = info
