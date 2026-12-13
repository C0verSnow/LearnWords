import json
import re

REQUIRED_FIELDS = ("Intuition", "Meaning", "Usage", "Examples", "Comparison", "MemoryTip")
OPTIONAL_FIELDS = ("Etymology", "WordFamily")
FIELDS = (*REQUIRED_FIELDS, *OPTIONAL_FIELDS)


def prompt(word):
    return (
        f"请为英语单词 {word} 制作学习内容。只返回一个 JSON 对象，不要 Markdown。"
        f"Word 必须为 {word}，其他键为 {', '.join(FIELDS)}。"
        f"其中 {', '.join(REQUIRED_FIELDS)} 必须为非空字符串；"
        f"{', '.join(OPTIONAL_FIELDS)} 为字符串，按词条实际情况填写，没有明确词根、词源或同根词时填空字符串 \"\"，绝不硬编。"
        "全程用中文大白话讲解，不要学术黑话，不返回音标或音频。"
        "Meaning：核心意思，简明直白；"
        "Intuition：用大白话讲清母语者听到这个词时的第一感觉和画面；"
        "Etymology：找出它的词根、词缀或词源故事，用大白话讲透怎么拼出这个意思；如果本身没有清晰可拆的词根/词源（例如基础原生词、专有名词或短语）就留空 \"\"；"
        "WordFamily：同根家族，列出 2–4 个常用同根词并附简短中文意思，帮助串记；没有明确同根词就留空 \"\"；"
        "Usage：常见使用场景和搭配；"
        "Examples：至少两条例句，每条含英文和中文翻译；"
        "Comparison：易混词对比；"
        "MemoryTip：一个接地气、好记的记忆小梗（谐音、画面、联想或顺口溜皆可）。"
    )


def parse_content(text, word):
    data = _decode_json_object(text)
    if not isinstance(data, dict) or data.get("Word") != word:
        raise ValueError("豆包回答的单词不匹配")
    if any(not isinstance(data.get(key), str) or not data[key].strip() for key in REQUIRED_FIELDS):
        raise ValueError("豆包回答缺少完整的解释字段")
    parsed = {"Word": word, **{key: data[key].strip() for key in REQUIRED_FIELDS}}
    for key in OPTIONAL_FIELDS:
        value = data.get(key)
        if value is None:
            parsed[key] = ""
        elif isinstance(value, str):
            parsed[key] = value.strip()
        else:
            raise ValueError(f"豆包回答的 {key} 字段必须是字符串")
    return parsed


def _decode_json_object(text):
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    candidates = [cleaned]
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    if fenced:
        candidates.append(fenced.group(1))
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if 0 <= start < end:
        candidates.append(cleaned[start:end + 1])
    for candidate in candidates:
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            continue
    raise ValueError("豆包回答不是完整 JSON")
