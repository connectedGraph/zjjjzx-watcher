"""语义研判：调用 OpenAI 兼容接口，经本机网关或直连厂商。"""

from __future__ import annotations

import concurrent.futures
import json
import os
import re
import urllib.error
import urllib.request
from typing import Any

from .models import Job, Teacher, grade_name


class LLMError(RuntimeError):
    pass


SYSTEM_PROMPT = (
    "你是家教匹配研判器。只依据给定条件与条目判断，不臆测。"
    "必须返回单个 JSON 对象，不要 Markdown 或额外文字。"
    "字段：pass(boolean)、confidence(0-1)、reason(string)、extracted(object)。"
    "extracted 对需求单包含 subject、grade、grade_rank、hourly_rate_min、hourly_rate_max、"
    "mode、schedule_text；对教师简历包含 subjects、education、cities、strengths。"
    "无法确定的数值用 null，文本用空字符串。"
)


def _api_key(config: dict[str, Any]) -> str:
    llm = config.get("llm", {})
    key = os.environ.get(llm.get("api_key_env", "LLM_API_KEY"), "")
    if key:
        return key
    # 本机网关默认密钥写在 ~/llm.yaml，读取失败则留空
    gateway = os.path.expanduser("~/llm.yaml")
    try:
        with open(gateway, encoding="utf-8") as stream:
            for line in stream:
                if line.strip().startswith("api_key:"):
                    return line.split(":", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def available(config: dict[str, Any]) -> bool:
    return bool(config.get("llm", {}).get("enabled")) and bool(_api_key(config))


def _post(config: dict[str, Any], messages: list[dict[str, str]], temperature: float = 0) -> dict:
    llm = config.get("llm", {})
    base_url = (llm.get("base_url") or "http://127.0.0.1:8787/v1").rstrip("/")
    payload = {
        "model": llm.get("model") or "workbuddy/glm-5.3-flash",
        "temperature": temperature,
        "messages": messages,
        "response_format": {"type": "json_object"},
    }
    request = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": f"Bearer {_api_key(config)}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=float(llm.get("timeout_seconds", 45))) as response:
            result = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError) as error:
        raise LLMError(f"语义接口请求失败：{error}") from error
    try:
        content = result["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as error:
        raise LLMError("语义接口无有效回复") from error
    return _parse_json(content)


def _parse_json(content: str) -> dict:
    text = (content or "").strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if fenced:
        text = fenced.group(1)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if not match:
            raise LLMError("语义接口未返回 JSON") from None
        try:
            data = json.loads(match.group(0))
        except json.JSONDecodeError as error:
            raise LLMError("语义接口 JSON 无法解析") from error
    return data if isinstance(data, dict) else {}


def judge_job(config: dict[str, Any], job: Job, profile_text: str) -> dict[str, Any]:
    listing = "\n".join(
        [
            f"标题：{job.title}",
            f"年级：{job.grade}（{grade_name(job.grade_rank)}）",
            f"科目：{job.subject}",
            f"课酬：{job.price_text}",
            f"城市：{job.city}",
            f"地址：{job.address}",
            f"授课方式：{job.teaching_mode}",
            f"授课时间：{job.teaching_time}",
            f"具体要求：{job.requirements}",
            f"学生情况：{job.student_situation}",
            f"标签：{'、'.join(job.tags) or '无'}",
        ]
    )
    return _post(
        config,
        [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": f"教师条件：\n{profile_text}\n\n家教需求：\n{listing}",
            },
        ],
    )


def judge_teacher(config: dict[str, Any], teacher: Teacher, parent_text: str) -> dict[str, Any]:
    profile = "\n".join(
        [
            f"姓名：{teacher.name}",
            f"性别：{teacher.gender}",
            f"学历：{teacher.education}",
            f"学校：{teacher.school}",
            f"专业：{teacher.major}",
            f"可教科目：{'、'.join(teacher.subjects)}",
            f"授课方式：{'、'.join(teacher.modes)}",
            f"意向城市：{'、'.join(teacher.cities)}",
            f"教学经验：{teacher.experience}",
            f"自我介绍：{teacher.self_intro}",
            f"证书资质：{teacher.certificates}",
        ]
    )
    return _post(
        config,
        [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": f"家长需求：\n{parent_text}\n\n教师简历：\n{profile}",
            },
        ],
    )


def judge_many(config: dict[str, Any], tasks: list[tuple[str, Any, str]]) -> dict[str, dict]:
    """并发研判。tasks 为 (kind, model, profile_text)，kind 取 job 或 teacher。"""
    concurrency = int(config.get("llm", {}).get("concurrency", 4))
    results: dict[str, dict] = {}

    def run(task: tuple[str, Any, str]) -> tuple[str, dict]:
        kind, model, profile_text = task
        if kind == "job":
            return model.ext_id, judge_job(config, model, profile_text)
        return model.ext_id, judge_teacher(config, model, profile_text)

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        futures = {pool.submit(run, task): task for task in tasks}
        for future in concurrent.futures.as_completed(futures):
            kind, model, _ = futures[future]
            try:
                item_id, result = future.result()
                results[f"{kind}:{item_id}"] = result
            except Exception as error:  # 单个失败不影响整体
                results[f"{kind}:{model.ext_id}"] = {"pass": None, "reason": f"研判失败：{error}"}
    return results
