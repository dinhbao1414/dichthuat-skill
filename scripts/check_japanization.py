"""Find Chinese residue left in a Japanized episode before images and voices are made.

Checks every place the audience sees or hears:
  - ja / reading lines, role_labels, voice labels, on-screen labels, series name:
    no simplified-only hanzi (characters outside Japanese cp932), no source names
    from the series mapping, no Chinese-only terms (微信, 人民币, 3000元 ...).
  - vi lines: no source names, no yuan/NDT, WeChat, Trung Quốc ...
  - image prompts (## Cảnh NN in the plan's prompts file): no Chinese setting words
    (Chinese restaurant, yuan, qipao, red lanterns, Beijing, pinyin surnames ...),
    and each prompt should say the scene is in Japan.

Usage:
  python -X utf8 scripts/check_japanization.py <episode.json> [--bible <series>/series-bible.json]
      [--prompts <dg-veo3-prompts.md>] [--series-name "<Tên>"]
Exit code 1 when any error is found. A source element kept on purpose (a story
that is really about a foreign visitor, for example) goes in the bible's
"keep_foreign" list and is then allowed.
"""

import argparse
import json
from pathlib import Path
import re
import sys

ZH_TERMS = [
    "微信", "支付宝", "淘宝", "抖音", "微博", "拼多多", "美团", "滴滴", "人民币", "块钱",
    "户口", "彩礼", "高考", "春节", "春晚", "居委会", "单位", "领导", "红包", "相亲角",
    "广场舞", "查户口", "老乡", "身份证", "县城",
]
ZH_MONEY = re.compile(r"[0-9０-９〇一二三四五六七八九十百千万億]\s*(元|块|毛)(?![気々来年祖号化論的])")
VI_MARKERS = re.compile(
    r"nhân dân tệ|\bNDT\b|\bCNY\b|\bRMB\b|[0-9][0-9.,]*\s*(nghìn |ngàn |vạn |triệu )?tệ\b|Trung Quốc|"
    r"\bWeChat\b|\bAlipay\b|\bTaobao\b|\bDouyin\b|\bWeibo\b|hộ khẩu|sính lễ|thi đại học Cao khảo|"
    r"Bắc Kinh|Thượng Hải|Quảng Châu|Thâm Quyến|Hàng Châu|Tết Nguyên Đán", re.I)
PROMPT_MARKERS = re.compile(
    r"\bChin(a|ese)\b|\bPRC\b|\bMandarin\b|\byuan\b|\bRMB\b|\brenminbi\b|\bWeChat\b|\bAlipay\b|"
    r"\bWeibo\b|\bDouyin\b|\bTaobao\b|\bqipao\b|\bcheongsam\b|\bhanfu\b|\bmahjong\b|\bhutong\b|"
    r"\bdim sum\b|\bhot ?pot\b|\bred lanterns?\b|\bhanzi\b|\bsimplified characters\b|"
    r"\b(Beijing|Shanghai|Guangzhou|Shenzhen|Hangzhou|Chengdu|Wuhan|Chongqing|Tianjin|Hong Kong|Taipei)\b|"
    r"\b(Zhang|Wang|Liu|Chen|Zhao|Huang|Zhou|Xu|Zhu|Guo|Luo|Liang|Zheng|Xie|Deng|Xiao|Qian|"
    r"Jiang|Xue|Zhong|Qin|Cheng|Yang|Wei|Xin|Fang|Ming|Hui)\b", re.I)
JAPAN = re.compile(r"\bJapan(ese)?\b|\bTokyo\b|\bOsaka\b|\bKyoto\b", re.I)


def non_japanese_hanzi(text: str) -> list[str]:
    bad = []
    for ch in text:
        if "㐀" <= ch <= "鿿" or "豈" <= ch <= "﫿":
            try:
                ch.encode("cp932")
            except UnicodeEncodeError:
                bad.append(ch)
    return sorted(set(bad))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("episode", type=Path)
    parser.add_argument("--bible", type=Path)
    parser.add_argument("--prompts", type=Path)
    parser.add_argument("--series-name")
    args = parser.parse_args()

    ep = json.loads(args.episode.read_text(encoding="utf-8-sig"))
    bible = json.loads(args.bible.read_text(encoding="utf-8-sig")) if args.bible else {}
    keep = set(bible.get("keep_foreign") or [])
    source_names = [k for k in (bible.get("mapping") or {}) if k not in keep and re.search(r"[㐀-鿿]", k)]
    zh_terms = [t for t in ZH_TERMS if t not in keep]

    errors, warnings = [], []

    def flag(where, ident, text, reason):
        errors.append({"where": where, "id": ident, "reason": reason, "text": text[:160]})

    def check_ja(where, ident, text):
        if not text:
            return
        if bad := non_japanese_hanzi(text):
            flag(where, ident, text, "chữ Hán giản thể/không dùng ở Nhật: " + "".join(bad))
        for name in source_names:
            if name in text:
                flag(where, ident, text, f"còn tên/thuật ngữ nguồn: {name}")
        for term in zh_terms:
            if term in text:
                flag(where, ident, text, f"thuật ngữ chỉ có ở Trung Quốc: {term}")
        if ZH_MONEY.search(text):
            flag(where, ident, text, "tiền tệ Trung (元/块) — đổi sang 円")

    for line in ep.get("lines", []):
        ident = str(line.get("id"))
        check_ja("ja", ident, line.get("ja", ""))
        check_ja("reading", ident, line.get("reading", ""))
        vi = line.get("vi", "")
        for name in source_names:
            if name in vi:
                flag("vi", ident, vi, f"còn tên/thuật ngữ nguồn: {name}")
        if m := VI_MARKERS.search(vi):
            if m.group(0) not in keep:
                flag("vi", ident, vi, f"dòng Việt còn yếu tố Trung: {m.group(0)}")
    for role, label in (ep.get("role_labels") or {}).items():
        check_ja("role_labels", role, label)
    for role, meta in (ep.get("voices") or {}).items():
        if isinstance(meta, dict):
            check_ja("voices.label", role, meta.get("label", ""))
    for i, label in enumerate(ep.get("labels") or []):
        text = label[2] if isinstance(label, list) and len(label) > 2 else str(label.get("text", "")) if isinstance(label, dict) else ""
        check_ja("labels", str(i), text)
    if args.series_name:
        check_ja("series_name", "-", args.series_name)

    prompts_path = args.prompts
    if prompts_path is None:
        plan = args.episode.parent / "dg-veo3-plan.json"
        if plan.is_file():
            prompts_path = args.episode.parent / json.loads(plan.read_text(encoding="utf-8-sig")).get("prompts", "")
    prompt_count = 0
    if prompts_path and prompts_path.is_file():
        raw = prompts_path.read_text(encoding="utf-8-sig")
        for code, body in re.findall(r"(?ms)^## Cảnh (\d+)\s*\n\s*(.*?)(?=^## Cảnh |\Z)", raw):
            prompt_count += 1
            for m in PROMPT_MARKERS.finditer(body):
                if m.group(0) not in keep:
                    flag("prompt", code, body[max(0, m.start() - 60):m.end() + 60],
                         f"bối cảnh/tên Trung trong prompt ảnh: {m.group(0)}")
            if bad := non_japanese_hanzi(body):
                flag("prompt", code, body, "prompt có chữ Hán giản thể: " + "".join(bad))
            if not JAPAN.search(body):
                warnings.append({"where": "prompt", "id": code, "reason": "prompt không nói rõ bối cảnh Nhật (Japan/Tokyo...)"})
    elif ep.get("shots"):
        warnings.append({"where": "prompt", "id": "-", "reason": "không tìm thấy file prompt ảnh để kiểm"})

    print(json.dumps({"ok": not errors, "lines": len(ep.get("lines", [])), "prompts": prompt_count,
                      "errors": errors, "warnings": warnings}, ensure_ascii=False, indent=1))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
