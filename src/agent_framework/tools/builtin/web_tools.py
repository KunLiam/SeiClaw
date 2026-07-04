"""
免费、免 API Key 的公开 HTTP 工具（适合示例与个人使用）。

说明：第三方服务条款与稳定性以对方为准；生产环境请自行加缓存、限流与错误监控。
"""

from __future__ import annotations

import json
import re
from typing import Any, List

import httpx

from agent_framework.tools.base import Tool
from agent_framework.tools.decorators import tool

# 维基媒体 API 政策：必须提供可识别的 User-Agent，否则常见 403。
# https://meta.wikimedia.org/wiki/User-Agent_policy
_WIKIMEDIA_UA = (
    "KunClaw/0.1 (https://github.com/KunLiam/KunClaw; "
    "open-source agent framework; Wikipedia opensearch tool)"
)

# Frankfurter 已将 api.frankfurter.app 301 至 api.frankfurter.dev/v1（见官方公告）。
_FRANKFURTER_LATEST_URL = "https://api.frankfurter.dev/v1/latest"


async def _get_json(client: httpx.AsyncClient, url: str, *, params: dict[str, Any] | None = None) -> Any:
    r = await client.get(url, params=params, timeout=15.0)
    r.raise_for_status()
    return r.json()


@tool(
    name="get_weather",
    description="查询指定地点的当前天气概况（气温、湿度、风速等）。使用免费 Open-Meteo，无需密钥。",
)
async def get_weather(location: str) -> str:
    loc = (location or "").strip()
    if not loc:
        return "请提供城市或地区名称，例如：北京、上海、广州。"
    # The model may pass natural-language phrases as location.
    # Example: "现在长春市朝阳区的天气情况如何" -> "长春市朝阳区"
    loc = re.sub(r"^(现在|请问|帮我|麻烦|查询一下|查一下)", "", loc)
    loc = re.sub(r"(的)?(天气|气温|温度|湿度|风速)(情况)?(如何|怎么样|呢|是多少)?[？?]?$", "", loc).strip()
    loc = loc.strip("，,。.!！？? ")
    if not loc:
        return "地点名称不够明确，请直接给我城市或区县名，例如：长春市朝阳区。"

    try:
        async with httpx.AsyncClient() as client:
            candidate_names = [loc]
            if "市" in loc and not loc.endswith("市"):
                candidate_names.append(loc.split("市")[0] + "市")
            candidate_names.append(re.sub(r"(区|县|旗|镇|乡|街道)$", "", loc))
            # Keep order while removing empty/duplicate candidates.
            dedup_candidates: list[str] = []
            for name in candidate_names:
                clean_name = (name or "").strip()
                if clean_name and clean_name not in dedup_candidates:
                    dedup_candidates.append(clean_name)

            g0 = None
            for candidate in dedup_candidates:
                geo = await _get_json(
                    client,
                    "https://geocoding-api.open-meteo.com/v1/search",
                    params={"name": candidate, "count": 1, "language": "zh", "format": "json"},
                )
                results = geo.get("results") or []
                if results:
                    g0 = results[0]
                    break
            if not g0:
                return f"未找到与「{loc}」匹配的地点，请换更具体的名称试试。"

            lat, lon = g0["latitude"], g0["longitude"]
            name = g0.get("name", loc)
            admin = g0.get("admin1", "")
            country = g0.get("country", "")
            place = ", ".join(x for x in (name, admin, country) if x)

            fc = await _get_json(
                client,
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "current": "temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m",
                    "timezone": "auto",
                },
            )
            cur = fc.get("current") or {}
            t = cur.get("temperature_2m")
            h = cur.get("relative_humidity_2m")
            w = cur.get("wind_speed_10m")
            time = cur.get("time", "")
            lines = [f"地点：{place}（坐标约 {lat:.2f}, {lon:.2f}）", f"观测时间（当地）：{time}"]
            if t is not None:
                lines.append(f"气温约 {t}°C")
            if h is not None:
                lines.append(f"相对湿度约 {h}%")
            if w is not None:
                lines.append(f"10m 风速约 {w} km/h")
            lines.append("\n数据来自 Open-Meteo，仅供参考。")
            return "\n".join(lines)
    except httpx.TimeoutException:
        return "天气服务请求超时了，请稍后重试（可尝试更短地点名，如“长春朝阳区”）。"
    except httpx.HTTPError as exc:
        return f"天气服务暂时不可用（网络或接口异常：{exc.__class__.__name__}），请稍后重试。"
    except Exception as exc:
        return f"天气查询暂时失败（{exc.__class__.__name__}），请稍后重试。"


@tool(
    name="wikipedia_search",
    description="在维基百科中搜索词条标题与简介链接（中文站）。适合事实类、名词解释类问题。",
)
async def wikipedia_search(query: str, limit: int = 5) -> str:
    q = (query or "").strip()
    if not q:
        return "请提供要搜索的关键词。"
    lim = max(1, min(int(limit or 5), 10))
    wiki_headers = {
        "User-Agent": _WIKIMEDIA_UA,
        "Api-User-Agent": _WIKIMEDIA_UA,
        "Accept": "application/json",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    params = {
        "action": "opensearch",
        "search": q,
        "limit": lim,
        "namespace": "0",
        "format": "json",
        "utf8": 1,
    }
    data: Any = None
    lang_note = ""
    try:
        async with httpx.AsyncClient(headers=wiki_headers, follow_redirects=True, timeout=20.0) as client:
            for base in ("https://zh.wikipedia.org/w/api.php", "https://en.wikipedia.org/w/api.php"):
                try:
                    data = await _get_json(client, base, params=params)
                    if "en.wikipedia.org" in base:
                        lang_note = "（中文站不可用，以下为英文维基）"
                    break
                except httpx.HTTPStatusError as exc:
                    if exc.response is not None and exc.response.status_code == 403 and base.startswith("https://zh."):
                        continue
                    raise
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code if exc.response is not None else 0
        if code == 403:
            return (
                "维基百科 API 返回 403。常见原因：所在网络屏蔽维基、或请求未带合规 User-Agent。"
                "本工具已声明 User-Agent；若仍失败多为地区/运营商限制，可换网络或稍后再试。"
            )
        return f"维基百科请求失败（HTTP {code}），请稍后重试。"
    except httpx.HTTPError as exc:
        return f"维基百科暂时不可用（{exc.__class__.__name__}），请稍后重试。"
    if data is None:
        return "维基百科（中/英）均无法访问，请检查网络或稍后重试。"
    if not isinstance(data, list) or len(data) < 4:
        return "维基接口返回格式异常。"
    titles: List[str] = data[1] or []
    descs: List[str] = data[2] or []
    urls: List[str] = data[3] or []
    if not titles:
        return f"中文维基未找到与「{q}」直接匹配的条目，可换个关键词。"
    lines = [f"维基百科与「{q}」相关的结果{lang_note}："]
    for i, title in enumerate(titles):
        d = descs[i] if i < len(descs) else ""
        u = urls[i] if i < len(urls) else ""
        lines.append(f"- {title}: {d or '（无摘要）'} {u}".strip())
    lines.append("\n正文请以用户点击链接查阅为准。")
    return "\n".join(lines)


@tool(
    name="exchange_rate",
    description="查询两种 ISO 货币代码之间的汇率（如 USD 对 CNY）。使用免费 Frankfurter API，无需密钥。",
)
async def exchange_rate(from_currency: str, to_currency: str = "CNY") -> str:
    base = (from_currency or "USD").strip().upper()
    target = (to_currency or "CNY").strip().upper()
    async with httpx.AsyncClient(follow_redirects=True, timeout=20.0) as client:
        j = await _get_json(
            client,
            _FRANKFURTER_LATEST_URL,
            params={"from": base, "to": target},
        )
    rates = j.get("rates") or {}
    date = j.get("date", "")
    if not rates:
        return f"未获取到 {base}→{target} 的汇率，请检查货币代码（如 USD、EUR、CNY）。"
    rate = rates.get(target)
    if rate is None:
        return f"返回中未包含 {target}，原始数据：{json.dumps(j, ensure_ascii=False)}"
    return f"1 {base} ≈ {rate} {target}（日期 {date}，Frankfurter 公开数据，仅供参考。）"


@tool(
    name="random_fact",
    description="返回一条随机冷知识（英文）。来自公开 uselessfacts 接口，仅供娱乐。",
)
async def random_fact() -> str:
    async with httpx.AsyncClient() as client:
        j = await _get_json(client, "https://uselessfacts.jsph.pl/api/v2/facts/random", params={"language": "en"})
    text = j.get("text") or json.dumps(j, ensure_ascii=False)
    return f"{text}\n\n（来源: uselessfacts.jsph.pl）"


def builtin_web_tools() -> List[Tool]:
    """供示例或自建 Agent 一键注册。"""
    return [get_weather, wikipedia_search, exchange_rate, random_fact]
