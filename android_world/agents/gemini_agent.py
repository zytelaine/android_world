import os
import time
import subprocess
import re
from typing import Optional

from android_world.agents import base_agent
from vertexai.generative_models import GenerativeModel, SafetySetting, HarmCategory, HarmBlockThreshold, Part
import vertexai

# 环境初始化
os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = "./gemini-oz-llm-01583c193c45.json"
vertexai.init(project="gemini-oz-llm", location="us-central1")

class GeminiAgent(base_agent.EnvironmentInteractingAgent):
    def __init__(self, env):
        super().__init__(env)
        self.env = env
        self.model = GenerativeModel(
            model_name="gemini-1.5-flash",
            generation_config={"temperature": 0},
        )
        self.safety_settings = {
            HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT: HarmBlockThreshold.BLOCK_NONE,
            HarmCategory.HARM_CATEGORY_HARASSMENT: HarmBlockThreshold.BLOCK_NONE,
            HarmCategory.HARM_CATEGORY_HATE_SPEECH: HarmBlockThreshold.BLOCK_NONE,
            HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT: HarmBlockThreshold.BLOCK_NONE,
        }
        self._start_screen_recording()

    def _start_screen_recording(self):
        # 启动录屏保存到 /sdcard/androidworld_run.mp4
        subprocess.Popen(["adb", "shell", "screenrecord", "/android_world/androidworld_run.mp4"])

    def step(self, task_goal: str):
        screenshot_path = "/tmp/aw_screen.png"
        subprocess.run(["adb", "exec-out", "screencap", "-p"], stdout=open(screenshot_path, "wb"))

        with open(screenshot_path, "rb") as f:
            image_bytes = f.read()

        img_part = Part.from_data(data=image_bytes, mime_type="image/png")

        prompt = (
            f"You are asked to complete the following task: {task_goal}\n\n"
            "Imagine that you are imitating humans operating an Android device for a task step by step.\n"
            "At each stage, you can see the Android screen like humans by a screenshot.\n"
            "You need to decide on the next action to take.\n"
            "You can tap on an element, long-press an element, swipe, input text, open an app,\n"
            "or use the keyboard enter, home, or back key.\n"
            "One next step means one operation from these actions.\n"
            "For typing, you can directly use input_text. You should not attempt to submit forms or create accounts.\n"
            "Terminate only when the task is complete or cannot proceed.\n\n"
            "Please output your response in the following format:\n"
            "Reason: (brief reasoning for action)\n"
            "Action: JSON with one of the following formats:\n"
            "- {\"action_type\": \"click\", \"x\": 100, \"y\": 200}\n"
            "- {\"action_type\": \"input_text\", \"text\": \"hello\"}\n"
            "- {\"action_type\": \"navigate_home\"}\n"
            "- {\"action_type\": \"navigate_back\"}\n"
            "- {\"action_type\": \"swipe\", \"x1\": 300, \"y1\": 1000, \"x2\": 300, \"y2\": 300}\n"
            "- {\"action_type\": \"open_app\", \"app_name\": \"Settings\"}\n"
            "\nThink carefully about the screen before deciding the action.\n"
            "如果任务目标是“替换文本”，请先全选并清除原有内容，然后再输入新的文本。\n"
            "如果界面中未找到目标控件，可尝试滑动屏幕以查看更多内容。"
            "当前你已经打开了系统设置页面，请不要重复打开，直接查找并点击“显示”、“Display”或“Brightness”设置项。"
            "如果你执行了搜索（input_text），请记得点击搜索结果或按下回车（模拟点击第一个搜索结果）。"
            "One next step means one operation from these actions.\n"
            "For typing, you should first tap the text box, then use input_text.\n"

        )

        response = self.model.generate_content(
            [prompt, img_part],
            safety_settings=self.safety_settings
        )

        text = response.text
        print("[Gemini 输出]\n", text)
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
        # 放在函数最前面
        SCREENSHOT_RESOLUTION = (720, 1600)
        DEVICE_RESOLUTION = (1080, 1920)
        scale_x = DEVICE_RESOLUTION[0] / SCREENSHOT_RESOLUTION[0]
        scale_y = DEVICE_RESOLUTION[1] / SCREENSHOT_RESOLUTION[1]

        t = action.get("action_type", "").lower()
        if t == "click":
            x = action.get("x")
            y = action.get("y")
            if x is not None and y is not None:
                real_x = int(x * scale_x)
                real_y = int(y * scale_y)
                print(f"[点击缩放] 原始坐标: ({x}, {y}) → 实际坐标: ({real_x}, {real_y})")
                subprocess.run(["adb", "shell", "input", "tap", str(real_x), str(real_y)])
        elif t == "input_text":
            text = action.get("text")
            if text:
                subprocess.run(["adb", "shell", "input", "tap", "200", "1400"])  # Y 坐标根据屏幕适配
                time.sleep(1)
                subprocess.run(["adb", "shell", "input", "text", text])
                time.sleep(1)
                subprocess.run(["adb", "shell", "input", "keyevent", "66"])  # Enter键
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
                subprocess.run([
                    "adb", "shell", "am", "start", "-n",
                    "com.google.android.apps.messaging/.ui.ConversationListActivity"
                ])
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

