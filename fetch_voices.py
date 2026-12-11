#!/usr/bin/env python3
"""
世界の国名・現地読み ── 人の声の録音をHTMLに取り込むスクリプト

使い方:
  1. このファイルを index.html（country-endonyms.html）と同じフォルダに置く
  2. そのフォルダでターミナルを開き、次を実行
       Mac:      python3 fetch_voices.py
       Windows:  python fetch_voices.py   (または py fetch_voices.py)
  3. 20〜40分ほど待つと country-endonyms-offline.html ができます（途中で閉じても、再実行で続きから再開）。
     録音が中に入っているので、スマホに送ればオフラインでも再生できます。

録音は Wikimedia Commons（Lingua Libre・Wiktionary）のものです。
それぞれの録音の出典ページは、HTML の「出典」リンクから確認できます。
追加のライブラリは不要です（Python 3.8 以上）。
"""
import asyncio
import base64
import importlib
import site
import subprocess
import json
import os
import re
import ssl
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

INPUT = "index.html" if os.path.exists("index.html") else "country-endonyms.html"
OUTPUT = "country-endonyms-offline.html"
CACHE = "voices_cache.json"   # 取り込み途中の結果。中断しても、次回はここから続きを再開します
MAX_PER_ROW = 2          # 1つの単語につき取り込む録音の最大数（増やすとファイルが大きくなります）
API_INTERVAL = 0.5       # 検索リクエストの間隔（秒）
MEDIA_INTERVAL = 1.5     # 音声ファイルのダウンロード間隔（秒）
API = "https://commons.wikimedia.org/w/api.php"
UA = ("CountryEndonymsVoiceFetcher/1.1 (personal language-study script; downloads a few hundred "
      "pronunciation clips once, sequentially) Python-urllib/%d.%d" % sys.version_info[:2])
MARKER = "let EMBED = null; /*__EMBED__*/"
MARKER_TTS = "let EMBED_TTS = null; /*__EMBED_TTS__*/"

# 録音ファイル名で使われる言語コード（Lingua Libre は ISO 639-3、Wiktionary は主に ISO 639-1）
ISO3 = {"ja":["jpn"],"zh":["cmn","zho"],"ko":["kor"],"mn":["mon","khk"],"fil":["fil","tgl"],"vi":["vie"],"th":["tha"],"lo":["lao"],"km":["khm"],"my":["mya"],"ms":["msa","zsm","zlm"],"en":["eng"],"ta":["tam"],"id":["ind"],"pt":["por"],"tet":["tet","tdt"],"hi":["hin"],"ur":["urd"],"bn":["ben"],"si":["sin"],"ne":["nep","npi"],"dz":["dzo"],"dv":["div"],"ps":["pus","pbt","pbu"],"fa":["fas","pes","prs"],"kk":["kaz"],"uz":["uzb","uzn"],"tk":["tuk"],"ky":["kir"],"tg":["tgk"],"ar":["ara","arb","arz","ary","apc","ajp","acm","aeb"],"he":["heb"],"tr":["tur"],"ga":["gle"],"fr":["fra"],"de":["deu","gsw"],"it":["ita"],"es":["spa"],"nl":["nld"],"lb":["ltz"],"rm":["roh"],"ca":["cat"],"mt":["mlt"],"el":["ell"],"da":["dan"],"nb":["nob","nor"],"nn":["nno","nor"],"sv":["swe"],"fi":["fin"],"is":["isl"],"et":["est","ekk"],"lv":["lav","lvs"],"lt":["lit"],"pl":["pol"],"cs":["ces"],"sk":["slk"],"hu":["hun"],"sl":["slv"],"hr":["hrv","hbs"],"bs":["bos","hbs"],"sr":["srp","hbs"],"cnr":["cnr","srp","hbs"],"mk":["mkd"],"sq":["sqi","als","aln"],"bg":["bul"],"ro":["ron"],"uk":["ukr"],"be":["bel"],"ru":["rus"],"ka":["kat"],"hy":["hye"],"az":["aze","azj"],"am":["amh"],"ti":["tir"],"so":["som"],"sw":["swa","swh"],"rw":["kin"],"rn":["run"],"sg":["sag"],"af":["afr"],"zu":["zul"],"st":["sot"],"ss":["ssw"],"mg":["mlg","plt"],"zdj":["zdj","swb"],"ht":["hat"],"mi":["mri"],"tpi":["tpi"],"fj":["fij"],"bi":["bis"],"sm":["smo"],"to":["ton"],"gil":["gil"],"tvl":["tvl"],"na":["nau"],"mh":["mah"],"pau":["pau"]}
PFX = {"nb":["nb","no"],"nn":["nn","no"],"he":["he","iw"],"fil":["fil","tl"],"zh":["zh","cmn"],"sr":["sr","sh"],"hr":["hr","sh"],"bs":["bs","sh"],"cnr":["sr","sh"],"fa":["fa","prs"]}
EXT = r"(wav|ogg|oga|opus|mp3|flac|webm)"

try:
    sys.stdout.reconfigure(errors="replace")
except Exception:
    pass


def ssl_context():
    try:
        import certifi  # あれば使う
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


CTX = ssl_context()


_last = {"api": 0.0, "media": 0.0}


def throttle(kind):
    """Wikimedia に負荷をかけないよう、リクエストの間隔をあける"""
    gap = API_INTERVAL if kind == "api" else MEDIA_INTERVAL
    wait = _last[kind] + gap - time.monotonic()
    if wait > 0:
        time.sleep(wait)
    _last[kind] = time.monotonic()


def get(url, binary=False, tries=8):
    kind = "media" if binary else "api"
    backoff = 10
    for attempt in range(tries):
        throttle(kind)
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Api-User-Agent": UA})
            with urllib.request.urlopen(req, context=CTX, timeout=40) as r:
                data = r.read()
                return data if binary else json.loads(data.decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < tries - 1:
                try:
                    ra = int(e.headers.get("Retry-After", "0"))
                except ValueError:
                    ra = 0
                wait = min(max(ra, backoff), 300)
                print(f"    …サーバーが混み合っています（{e.code}）。{wait}秒待ってから続けます")
                time.sleep(wait)
                backoff = min(backoff * 2, 300)
                # 断られたら、以降の間隔も少し広げる
                globals()["API_INTERVAL" if kind == "api" else "MEDIA_INTERVAL"] *= 1.5
                continue
            raise
        except urllib.error.URLError as e:
            if isinstance(e.reason, ssl.SSLError):
                sys.exit("\nSSL証明書のエラーです。Mac の場合は「アプリケーション › Python 3.x › Install Certificates.command」を"
                         "一度実行してから、もう一度お試しください。")
            if attempt < tries - 1:
                time.sleep(backoff)
                continue
            raise


def api(**params):
    params.update(format="json")
    return get(API + "?" + urllib.parse.urlencode(params))


def nw(s):
    return unicodedata.normalize("NFC", str(s)).replace("_", " ").strip().lower()


def strip(s):
    d = unicodedata.normalize("NFD", s)
    return unicodedata.normalize("NFC", "".join(ch for ch in d if not unicodedata.combining(ch)))


# 録音ファイル名の「言語コード-地域-単語」の地域部分として認めるもの（ISO 3166 の国コードなど）
REGION_OK = set("""ad ae af ag ai al am ao aq ar as at au aw ax az ba bb bd be bf bg bh bi bj bl bm bn bo bq br bs bt bv bw by bz
ca cc cd cf cg ch ci ck cl cm cn co cr cu cv cw cx cy cz de dj dk dm do dz ec ee eg eh er es et fi fj fk fm fo fr ga gb gd ge gf gg
gh gi gl gm gn gp gq gr gs gt gu gw gy hk hm hn hr ht hu id ie il im in io iq ir is it je jm jo jp ke kg kh ki km kn kp kr kw ky kz
la lb lc li lk lr ls lt lu lv ly ma mc md me mf mg mh mk ml mm mn mo mp mq mr ms mt mu mv mw mx my mz na nc ne nf ng ni nl no np nr
nu nz om pa pe pf pg ph pk pl pm pn pr ps pt pw py qa re ro rs ru rw sa sb sc sd se sg sh si sj sk sl sm sn so sr ss st sv sx sy sz
tc td tf tg th tj tk tl tm tn to tr tt tv tw tz ua ug um us uy uz va vc ve vg vi vn vu wf ws ye yt za zm zw
uk lat png paris sursilv""".split())
# アラビア文字の母音記号（シャッダ以外）は書いても書かなくても同じ単語
AR_MARKS = re.compile("[ـً-ِْ-ٰٟ]")
LL_CAT = "Category:Lingua Libre pronunciation by "
# 母音記号を外すと別の単語と同じつづりになるもの（عُمان オマーン と عَمّان アンマン など）は、記号ごと一致したものだけ使う
STRICT = {"عُمان"}


def norm(s, strict=False):
    return nw(s) if strict else AR_MARKS.sub("", nw(s))


def search_words(n):
    if len(n) > 5 and n[5]:
        base = list(n[5])
    else:
        base = []
        for w in ([n[4]] if len(n) > 4 and n[4] else []) + [n[0]]:
            if w not in base:
                base.append(w)
    out = []
    for w in base:
        for v in ((w,) if n[0] in STRICT else (w, AR_MARKS.sub("", w))):
            if v not in out:
                out.append(v)
    return out


def match_words(n):
    if len(n) > 5 and n[5]:
        return list(n[5])
    ws = search_words(n)
    return ws if n[0] in ws else ws + [n[0]]


def match_title(t, n):
    """ファイル名がこの単語の録音なら {rank, speaker, tail} を返す"""
    m = re.match(r"^File:(.+)\." + EXT + r"$", t, re.I)
    if not m:
        return None
    rest = m.group(1)
    base = n[3].split("-")[0]
    i3 = ISO3.get(base, [])
    pf = PFX.get(base, [base])
    ll = re.match(r"^LL-Q\d+ \(([a-z]{3})\)-(.+)$", rest, re.I)
    strict = n[0] in STRICT
    for w in (match_words(n) if not strict else [n[0]]):
        W = norm(w, strict)
        if ll:
            if ll.group(1).lower() not in i3:
                return None
            tail = norm(ll.group(2), strict)
            if tail.endswith("-" + W) and len(tail) > len(W) + 1:
                o = AR_MARKS.sub("", unicodedata.normalize("NFC", ll.group(2)).replace("_", " ").strip())
                sp = o[:len(o) - len(W) - 1]
                return {"rank": 1, "speaker": sp, "tail": tail, "word": W}
            continue
        r = norm(rest, strict)
        for c in pf + i3:
            c = c.lower()
            if not r.startswith(c + "-"):
                continue
            body = r[len(c) + 1:]
            for cand in [W] + [W + d for d in "123456789"]:
                if body == cand:
                    return {"rank": 0, "speaker": ""}
                if body.endswith("-" + cand):
                    mid = body[:-(len(cand) + 1)].split("-")
                    if all(s in REGION_OK for s in mid):
                        return {"rank": 0, "speaker": ""}
    return None


def ll_ok(h, cats):
    """Lingua Libre の録音: 話者名にハイフンがあると単語の区切りがあいまいなので、話者カテゴリで確かめる
    話者の部分は「ユーザー名」か「表示名 (ユーザー名)」。カテゴリはユーザー名で付いている"""
    if h["rank"] != 1:
        return True
    speakers = [norm(c[len(LL_CAT):]) for c in cats if c.startswith(LL_CAT)]
    if speakers:
        return any(h["tail"] == s + "-" + h["word"] or h["tail"].endswith(" (" + s + ")-" + h["word"])
                   for s in speakers)
    return "-" not in h["speaker"]


def mime_of(url):
    u = url.lower().split("?")[0]
    for ext, mime in ((".mp3", "audio/mpeg"), (".wav", "audio/wav"), (".ogg", "audio/ogg"), (".oga", "audio/ogg"),
                      (".opus", "audio/ogg"), (".flac", "audio/flac"), (".webm", "audio/webm")):
        if u.endswith(ext):
            return mime
    return ""


def resolve(titles):
    j = api(action="query", titles="|".join(titles), prop="videoinfo|imageinfo|categories",
            viprop="url|derivatives", iiprop="url", cllimit="max")
    out = {}
    for pg in (j.get("query", {}).get("pages", {}) or {}).values():
        vi = (pg.get("videoinfo") or [None])[0]
        ii = (pg.get("imageinfo") or [None])[0]
        info = vi or ii
        if not info:
            continue
        cands = []
        for d in (vi or {}).get("derivatives", []) or []:
            cands.append((d.get("src", ""), (d.get("type") or mime_of(d.get("src", ""))).split(";")[0]))
        cands.append((info["url"], mime_of(info["url"])))
        cands = [(("https:" + u) if u.startswith("//") else u, t) for u, t in cands if u]
        # iPhone でも鳴る形式を優先: mp3 > wav > その他
        order = {"audio/mpeg": 0, "audio/wav": 1, "audio/x-wav": 1}
        cands.sort(key=lambda c: order.get(c[1], 5))
        page = info.get("descriptionurl") or ("https://commons.wikimedia.org/wiki/" + urllib.parse.quote(pg["title"]))
        cats = [c["title"] for c in pg.get("categories", []) or []]
        out[pg["title"]] = {"cands": cands, "page": page, "cats": cats}
    return out


def search(q):
    j = api(action="query", list="search", srnamespace="6", srlimit="500", srprop="", srsearch=q)
    return [r["title"] for r in j.get("query", {}).get("search", [])]


def find_hits(n):
    def collect(queries):
        titles = []
        for q in queries:
            for t in search(q):
                if t not in titles:
                    titles.append(t)
        hits, stems = [], set()
        for t in titles:
            r = match_title(t, n)
            stem = nw(t.rsplit(".", 1)[0])
            if r and stem not in stems:   # 同じ録音の別形式（.ogg と .oga など）は1つだけ
                stems.add(stem)
                hits.append(dict(t=t, **r))
        return hits

    words = search_words(n)
    hits = collect(['intitle:"%s" filetype:audio' % w for w in words])
    if not hits:
        # 該当が多すぎて埋もれている場合に備え、言語コードで絞ってもう一度探す
        base = n[3].split("-")[0]
        qs = []
        for w in words:
            for c in PFX.get(base, [base])[:2]:
                qs.append('intitle:"%s %s" filetype:audio' % (c, w))
            for c in ISO3.get(base, [])[:2]:
                qs.append('intitle:"%s" intitle:"%s" intitle:"LL" filetype:audio' % (w, c))
        hits = collect(qs)
    hits.sort(key=lambda h: h["rank"])
    return hits[:8]


def process(n):
    hits = find_hits(n)
    if not hits:
        return []
    info = resolve([h["t"] for h in hits])
    recs = []
    for h in hits:
        if len(recs) >= MAX_PER_ROW:
            break
        i = info.get(h["t"])
        if not i or not ll_ok(h, i["cats"]):
            continue
        for url, mime in i["cands"]:
            try:
                data = get(url, binary=True)
            except urllib.error.HTTPError as e:
                if e.code in (429, 500, 502, 503, 504):
                    raise  # 混雑で取れなかった単語は保存せず、次回やり直す
                continue
            except Exception:
                continue
            if len(data) < 200 or len(data) > 3_000_000:
                continue
            mime = mime or "audio/mpeg"
            recs.append({"src": "data:%s;base64,%s" % (mime, base64.b64encode(data).decode("ascii")),
                         "speaker": h["speaker"], "page": i["page"], "t": h["t"],
                         "verified": h["rank"] == 1 and "-" in h["speaker"]})
            break
    return recs


# ───────── 追加の探し方: Wikidata（国の発音データ・語彙素）と Wiktionary のページ ─────────
WIKIDATA = "https://www.wikidata.org/w/api.php"
WIKT_HOST = {"nb": "no", "cnr": "sh", "fil": "tl"}
EXTRA_LANG = {"cnr": {"sr", "sh", "hbs"}, "zh": {"cmn"}, "fil": {"tl", "tgl"}, "nb": {"no"}, "nn": {"no"},
              "ms": {"zsm"}, "fa": {"prs"}, "sr": {"sh", "hbs"}, "bs": {"sh", "hbs"}, "hr": {"sh", "hbs"}}
_dead_hosts = set()


def api_at(base, **params):
    host = urllib.parse.urlparse(base).netloc
    if host in _dead_hosts:
        raise urllib.error.URLError("skip")
    params.update(format="json")
    try:
        return get(base + "?" + urllib.parse.urlencode(params), tries=3)
    except urllib.error.HTTPError:
        raise
    except urllib.error.URLError:
        _dead_hosts.add(host)   # 存在しない言語版などは以後たずねない
        raise


def lang_set(n):
    base = n[3].split("-")[0].lower()
    s = {base} | {c.lower() for c in PFX.get(base, [])} | {c.lower() for c in ISO3.get(base, [])}
    return s | EXTRA_LANG.get(base, set())


def file_lang_ok(title, n):
    stem = title[5:].rsplit(".", 1)[0]
    m = re.match(r"^LL-Q\d+ \(([a-z]{3})\)-", stem, re.I)
    first = m.group(1) if m else stem.split("-")[0]
    return first.lower() in lang_set(n)


def is_audio(title):
    return re.search(r"\." + EXT + r"$", title, re.I) is not None


_lang_codes, _country = {}, {}


def lang_item_codes(qids):
    need = [q for q in qids if q not in _lang_codes]
    for i in range(0, len(need), 50):
        j = api_at(WIKIDATA, action="wbgetentities", ids="|".join(need[i:i + 50]), props="claims")
        for q, ent in (j.get("entities") or {}).items():
            codes = set()
            for prop in ("P218", "P219", "P220", "P305"):
                for cl in (ent.get("claims") or {}).get(prop, []):
                    v = ((cl.get("mainsnak") or {}).get("datavalue") or {}).get("value")
                    if isinstance(v, str):
                        codes |= {v.lower(), v.lower().split("-")[0]}
            _lang_codes[q] = codes
    return {q: _lang_codes.get(q, set()) for q in qids}


def country_audio(iso2):
    """国の Wikidata 項目に登録された発音（P443）と、その言語"""
    if iso2 in _country:
        return _country[iso2]
    out = []
    j = api_at(WIKIDATA, action="query", list="search", srsearch="haswbstatement:P297=" + iso2.upper(),
               srlimit="3", srprop="")
    hits = [r["title"] for r in (j.get("query") or {}).get("search", [])]
    if hits:
        c = api_at(WIKIDATA, action="wbgetclaims", entity=hits[0], property="P443")
        tmp, need = [], set()
        for cl in (c.get("claims") or {}).get("P443", []):
            fn = ((cl.get("mainsnak") or {}).get("datavalue") or {}).get("value")
            qs = [((qq.get("datavalue") or {}).get("value") or {}).get("id")
                  for qq in (cl.get("qualifiers") or {}).get("P407", [])]
            qs = [q for q in qs if q]
            if fn:
                tmp.append(("File:" + fn, qs))
                need |= set(qs)
        codes = lang_item_codes(sorted(need))
        out = [(t, set().union(*[codes[q] for q in qs]) if qs else set()) for t, qs in tmp]
    _country[iso2] = out
    return out


def lexeme_audio(n):
    """Wikidata の語彙素（単語ごとのデータ）で、つづりが一致する語形に付いた発音"""
    strict = n[0] in STRICT
    words = [n[0]] if strict else match_words(n)
    lids = []
    for w in words:
        j = api_at(WIKIDATA, action="query", list="search", srnamespace="146", srsearch=w, srlimit="10", srprop="")
        for r in (j.get("query") or {}).get("search", []):
            lid = r["title"].split(":")[-1]
            if lid not in lids:
                lids.append(lid)
    if not lids:
        return []
    j = api_at(WIKIDATA, action="wbgetentities", ids="|".join(lids[:50]))
    targets, ls, out = {norm(w, strict) for w in words}, lang_set(n), []
    for ent in (j.get("entities") or {}).values():
        for f in ent.get("forms", []) or []:
            reps = f.get("representations") or {}
            if not any(norm(r.get("value", ""), strict) in targets and code.split("-")[0].lower() in ls
                       for code, r in reps.items()):
                continue
            for cl in (f.get("claims") or {}).get("P443", []):
                fn = ((cl.get("mainsnak") or {}).get("datavalue") or {}).get("value")
                if fn:
                    out.append("File:" + fn)
    return out


def wiktionary_audio(n):
    """その言語の Wiktionary と英語版 Wiktionary で、見出し語のページに載っている同じ言語の録音"""
    base = n[3].split("-")[0]
    titles = []
    for w in ([n[0]] if n[0] in STRICT else match_words(n)):
        for v in (w, w[:1].upper() + w[1:], w[:1].lower() + w[1:]):
            if v not in titles:
                titles.append(v)
    out = []
    for host in dict.fromkeys([WIKT_HOST.get(base, base), "en"]):
        try:
            j = api_at("https://%s.wiktionary.org/w/api.php" % host, action="query", titles="|".join(titles[:50]),
                       prop="images", imlimit="max", redirects="1")
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504):
                raise
            continue
        except Exception:
            continue
        for pg in ((j.get("query") or {}).get("pages") or {}).values():
            for im in pg.get("images", []) or []:
                t = "File:" + im["title"].split(":", 1)[-1]   # 「Datei:」「Plik:」なども File: にそろえる
                if is_audio(t) and file_lang_ok(t, n):
                    out.append(t)
    return out


def letters(s):
    return re.sub(r"[\W\d_]+", "", strip(nw(s)))


def wikt_name_ok(t, n, country_en):
    """Wiktionary のページから見つけた録音は、ファイル名の単語部分が見出し語（またはそのローマ字）と一致するものだけ使う。
    同じページにある別の語（例: คนไทย のページの「ไทย」）や、閩南語（zh-nan）などの別の言葉を除くため"""
    stem, ext = t[5:].rsplit(".", 1)
    m = re.match(r"^LL-Q\d+ \([a-z]{3}\)-(.+)$", stem, re.I)
    if m:
        paren = re.findall(r"\(([^)]*)\)", m.group(1))
        if paren and not all(letters(x) in letters(country_en or "") for x in paren):
            return False
        bare = re.sub(r"\s*\([^)]*\)\s*$", "", stem)
        return match_title("File:%s.%s" % (bare, ext), n) is not None
    segs = stem.split("-")
    i = 1
    while i < len(segs) - 1 and segs[i].lower() in REGION_OK:
        i += 1
    word = "-".join(segs[i:])
    paren = re.findall(r"\(([^)]*)\)", word)
    if paren and not all(letters(x) in letters(country_en or "") for x in paren):
        return False   # 例: Dominican (Republic) はドミニカ共和国の方
    word = letters(re.sub(r"\([^)]*\)", "", word))
    return bool(word) and word in {letters(n[0]), letters(n[1])} | {letters(w) for w in match_words(n)}


def process_extra(n, iso2, name_unique, country_en=""):
    cands = []
    if iso2:
        ls = lang_set(n)
        for t, codes in country_audio(iso2):
            if not is_audio(t):
                continue
            lang_ok = bool({c.split("-")[0] for c in codes} & ls) if codes else file_lang_ok(t, n)
            if lang_ok and (name_unique or match_title(t, n)):
                cands.append((t, "Wikidata"))
    cands += [(t, "Wikidata") for t in lexeme_audio(n)]
    cands += [(t, "Wiktionary") for t in wiktionary_audio(n) if wikt_name_ok(t, n, country_en)]
    seen, uniq = set(), []
    for t, via in cands:
        stem = nw(t.rsplit(".", 1)[0])
        if stem not in seen:
            seen.add(stem)
            uniq.append((t, via))
    uniq = uniq[:6]
    if not uniq:
        return []
    info = resolve([t for t, via in uniq])
    recs = []
    for t, via in uniq:
        if len(recs) >= MAX_PER_ROW:
            break
        i = info.get(t.replace("_", " "))
        if not i:
            continue
        speakers = [c[len(LL_CAT):] for c in i["cats"] if c.startswith(LL_CAT)]
        for url, mime in i["cands"]:
            try:
                data = get(url, binary=True)
            except urllib.error.HTTPError as e:
                if e.code in (429, 500, 502, 503, 504):
                    raise
                continue
            except Exception:
                continue
            if len(data) < 200 or len(data) > 3_000_000:
                continue
            recs.append({"src": "data:%s;base64,%s" % (mime or "audio/mpeg", base64.b64encode(data).decode("ascii")),
                         "speaker": speakers[0] if speakers else "", "page": i["page"], "t": t, "via": via})
            break
    return recs


def revalidate(cache, rowmap, meta=None):
    """前の版で取り込んだ録音を新しいルールで見直す。別の単語だったものを外し、確かめられないものは取り直す"""
    first = cache.get("__v") != 2
    dropped = refetch = 0
    for key in [k for k in cache if not k.startswith("__")]:
        recs, n = cache[key], rowmap.get(key)
        if n is None:
            continue
        if not recs:
            if first:            # 検索方法を改良したので、前回「なし」だった単語も探し直す
                del cache[key]
                refetch += 1
            continue
        keep, unsure = [], False
        for r in recs:
            if r.get("via"):        # Wikidata の録音は登録情報を信頼し、Wiktionary の録音はファイル名を確かめる
                en = (meta or {}).get(key, (None, False, ""))[2]
                if r["via"] != "Wiktionary" or wikt_name_ok(r["t"], n, en):
                    keep.append(r)
                else:
                    dropped += 1
                continue
            h = match_title(r["t"], n)
            if not h:
                dropped += 1
            elif h["rank"] == 1 and "-" in h["speaker"] and not r.get("verified"):
                unsure = True   # 話者カテゴリでまだ確かめていないもの
            else:
                keep.append(r)
        if unsure or not keep:
            del cache[key]
            refetch += 1
        else:
            cache[key] = keep
    cache["__v"] = 2
    return dropped, refetch


# ───────── 合成音声（人の声が見つからなかった単語のため） ─────────
TTS_RATE = "-10%"     # 聞き取りやすいよう少しゆっくり
# 合成音声のない言語は、近い言語の声で読ませる: 言語 → (使う声の地域コード, ページに出す説明)
TTS_STANDIN = {
    "dz": ("ne-NP", "ネパール語の声で代用"), "dv": ("hi-IN", "ヒンディー語の声で代用"),
    "tk": ("tr-TR", "トルコ語の声で代用"), "ky": ("kk-KZ", "カザフ語の声で代用"),
    "tg": ("fa-IR", "ペルシア語の声で代用"), "be": ("ru-RU", "ロシア語の声で代用"),
    "ti": ("am-ET", "アムハラ語の声で代用"), "st": ("zu-ZA", "ズールー語の声で代用"),
    "ss": ("zu-ZA", "ズールー語の声で代用"), "ht": ("fr-FR", "フランス語の声で代用"),
    "rw": ("sw-KE", "スワヒリ語の声で代用"), "rn": ("sw-KE", "スワヒリ語の声で代用"),
    "sg": ("sw-KE", "スワヒリ語の声で代用"), "zdj": ("sw-KE", "スワヒリ語の声で代用"),
    "mi": ("en-NZ", "ニュージーランド英語の声で代用"), "cnr": ("bs-BA", "ボスニア語の声で代用"),
    **{l: ("id-ID", "インドネシア語の声で代用") for l in ("tpi", "fj", "bi", "sm", "to", "gil", "tvl", "na", "mh", "pau", "tet")},
}
# 代用の声で本来の発音に近くなるよう、読ませるつづりを置き換える
RESPELL = {
    "འབྲུག་ཡུལ་": "द्रुक युल", "འབྲུག་པ་": "द्रुकपा", "འབྲུག་": "द्रुक",
    "ދިވެހިރާއްޖެ": "दिवेही राज्जे", "ދިވެހިން": "दिवेहिन", "ދިވެހި": "दिवेही",
    "тоҷикистонӣ": "تاجیکستانی", "тоҷикӣ": "تاجیکی",
    "Lesotho": "Lesutu", "Mosotho": "Mosutu", "Ayisyen": "Ayissien", "ayisyen": "ayissien",
    "Bêafrîka": "Beafrika", "Sāmoa": "Samoa", "tagata Sāmoa": "tangata Samoa",
    "Kiribati": "Kiribas", "I-Kiribati": "I-Kiribas", "Aelōn̄ in M̧ajeļ": "Aelon in Majel",
    "Timór Lorosa'e": "Timor Lorosae", "ema Timór": "ema Timor",
}
DEFAULT_LOCALE = {"ar": "ar-SA", "es": "es-ES", "en": "en-US", "pt": "pt-PT", "fr": "fr-FR", "de": "de-DE",
                  "it": "it-IT", "zh": "zh-CN", "sw": "sw-KE", "ms": "ms-MY", "ta": "ta-IN", "sr": "sr-RS",
                  "nl": "nl-NL", "ko": "ko-KR", "ro": "ro-RO", "sv": "sv-SE", "fa": "fa-IR"}


def load_edge_tts():
    try:
        return importlib.import_module("edge_tts")
    except ImportError:
        pass
    print("合成音声用のライブラリ edge-tts をインストールします…")
    for extra in ([], ["--user"]):
        r = subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", *extra, "edge-tts"])
        if r.returncode == 0:
            break
    importlib.invalidate_caches()
    try:
        sys.path.append(site.getusersitepackages())
    except Exception:
        pass
    return importlib.import_module("edge_tts")


def pick_tts_voice(voices, locale):
    voices = [v for v in voices if "Multilingual" not in v["ShortName"]]
    exact = [v for v in voices if v["Locale"].lower() == locale.lower()]
    if exact:
        return exact[0]
    base = locale.split("-")[0].lower()
    same = [v for v in voices if v["Locale"].lower().split("-")[0] == base]
    pref = [v for v in same if v["Locale"] == DEFAULT_LOCALE.get(base)]
    return (pref or same or [None])[0]


def tts_plan(n, voices):
    """この単語をどの声で、どのつづりで読ませるか"""
    lang = n[3]
    base = lang.split("-")[0]
    if base in TTS_STANDIN:
        loc, note = TTS_STANDIN[base]
        v = pick_tts_voice(voices, loc)
    else:
        v, note = pick_tts_voice(voices, lang), ""
    text = RESPELL.get(n[0]) or (n[4] if len(n) > 4 and n[4] else n[0])
    return v, text, note


def synthesize(edge_tts, text, voice):
    async def run():
        data = b""
        async for ch in edge_tts.Communicate(text, voice, rate=TTS_RATE).stream():
            if ch.get("type") == "audio":
                data += ch["data"]
        return data
    return asyncio.run(run())


def make_tts(rows, cache, save_cache):
    tts = cache.setdefault("__tts", {})
    todo = [(ja, n) for ja, n in rows
            if not cache.get(f"{n[3]}|{n[0]}|{n[1]}") and f"{n[3]}|{n[0]}|{n[1]}" not in tts]
    if not todo:
        return
    print(f"\n人の声がない {len(todo)} 件の単語に、合成音声を作ります。")
    try:
        edge_tts = load_edge_tts()
        voices = asyncio.run(edge_tts.list_voices())
    except Exception as e:
        print(f"合成音声のサービスに接続できませんでした（{e}）。合成音声なしで続けます。")
        return
    for idx, (ja, n) in enumerate(todo, 1):
        key = f"{n[3]}|{n[0]}|{n[1]}"
        v, text, note = tts_plan(n, voices)
        label = f"[{idx}/{len(todo)}] {ja} {n[0]}"
        if not v:
            print(f"{label}  … 使える声がありません")
            continue
        data = b""
        for attempt in range(3):
            try:
                data = synthesize(edge_tts, text, v["ShortName"])
                if data:
                    break
            except Exception as e:
                print(f"    …失敗しました（{e}）。やり直します")
                time.sleep(3 * (attempt + 1))
        if not data:
            print(f"{label}  … 作れませんでした。次回やり直します")
            continue
        tts[key] = {"src": "data:audio/mpeg;base64," + base64.b64encode(data).decode("ascii"),
                    "voice": v["ShortName"], "note": note}
        save_cache()
        print(f"{label}  … {v['ShortName']}" + (f"（{note}）" if note else ""))
        time.sleep(0.3)


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    src = os.path.join(here, sys.argv[1] if len(sys.argv) > 1 else INPUT)
    dst = os.path.join(here, OUTPUT)
    if not os.path.exists(src):
        sys.exit(f"{INPUT} が見つかりません。このスクリプトと同じフォルダに置いてください。")
    html = open(src, encoding="utf-8").read()
    if MARKER not in html:
        sys.exit("このHTMLは録音の取り込みに対応していない版です。最新の index.html をお使いください。")
    m = re.search(r"const D = (\[.*?\n\]);", html, re.S)
    block = "\n".join(l for l in m.group(1).splitlines() if not l.strip().startswith("//"))
    D = json.loads(block)
    def table(name):
        t = re.search(r"^const %s = (\{.*?\});\s*$" % name, html, re.S | re.M)
        return json.loads(t.group(1)) if t else {}
    SECTIONS = [("（人）", table("DEM")), ("（形容詞）", table("ADJ"))]

    rows = [(c[1], n) for c in D for n in c[3]]
    # その国の人・形容詞も同じ形にそろえる: [表記, ローマ字, カナ, 言語, 読み上げ用, 検索語, ラベル]
    for c in D:
        for suffix, src in SECTIONS:
            for d in src.get(c[1], []):
                tts = d[5] if len(d) > 5 else None
                rows.append((c[1] + suffix, [d[0], d[1], d[2], d[3], tts, None, d[4] if len(d) > 4 else None]))
    # 同じ単語を二度取りに行かない
    seen, uniq = set(), []
    for ja, n in rows:
        key = f"{n[3]}|{n[0]}|{n[1]}"
        if key not in seen:
            seen.add(key)
            uniq.append((ja, n))
    rows = uniq
    # 前回の続きから
    cache_path = os.path.join(here, CACHE)
    cache = {}
    if os.path.exists(cache_path):
        try:
            cache = json.load(open(cache_path, encoding="utf-8"))
        except Exception:
            cache = {}
    if not cache and os.path.exists(dst):
        # キャッシュを消していても、前回作った HTML に入っている録音は使い回す
        try:
            prev = open(dst, encoding="utf-8").read()
            em = re.search(r"let EMBED = (\{.*?\});\n", prev, re.S)
            if em:
                cache = json.loads(em.group(1))
                print(f"前回の {OUTPUT} から録音 {len(cache)} 件を読み込みました")
            et = re.search(r"let EMBED_TTS = (\{.*?\});\n", prev, re.S)
            if et:
                cache["__tts"] = json.loads(et.group(1))
        except Exception:
            cache = {}
    rowmap = {f"{n[3]}|{n[0]}|{n[1]}": n for ja, n in rows}
    ISO = table("ISO")
    meta = {}   # 単語 → (国の ISO コード, 国名として一意に決まるか, 国の英語名)
    for c in D:
        for n in c[3]:
            same = sum(1 for m in c[3] if m[3].split("-")[0] == n[3].split("-")[0])
            meta.setdefault(f"{n[3]}|{n[0]}|{n[1]}", (ISO.get(c[1]), same == 1, c[2]))
        for suffix, src in SECTIONS:
            for d in src.get(c[1], []):
                meta.setdefault(f"{d[3]}|{d[0]}|{d[1]}", (None, False, c[2]))
    if cache:
        dropped, refetch = revalidate(cache, rowmap, meta)
        if dropped or refetch:
            print(f"前回の結果を見直しました: 別の単語だった録音 {dropped} 件を除外、{refetch} 件を探し直します")
    todo = [(ja, n) for ja, n in rows if f"{n[3]}|{n[0]}|{n[1]}" not in cache]
    if cache:
        print(f"前回の続きから再開します（済み {len(rows) - len(todo)} 件 / 残り {len(todo)} 件）")
    print(f"{len(todo)} 件の単語（国名・その国の人・形容詞）について、1件ずつ順番に録音を探します。")
    print("Wikimedia に負荷をかけないようゆっくり進めるので、20〜40分ほどかかります。")
    print("途中で閉じても大丈夫です。もう一度実行すると続きから再開します。\n")

    def save_cache():
        tmp = cache_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fp:
            json.dump(cache, fp, ensure_ascii=False)
        os.replace(tmp, cache_path)

    failed = 0
    try:
        for idx, (ja, n) in enumerate(todo, 1):
            key = f"{n[3]}|{n[0]}|{n[1]}"
            label = f"[{idx}/{len(todo)}] {ja} {n[0]}"
            try:
                recs = process(n)
            except Exception as e:
                failed += 1
                print(f"{label}  … 取得できませんでした（{e}）。次回やり直します")
                continue
            cache[key] = recs
            save_cache()
            print(f"{label}  … {len(recs)}件" if recs else f"{label}  … なし")
        # 録音名から見つからなかった単語は、Wikidata と Wiktionary からも探す
        done_extra = set(cache.get("__extra", []))
        extra = [(ja, n) for ja, n in rows
                 if cache.get(f"{n[3]}|{n[0]}|{n[1]}") == [] and f"{n[3]}|{n[0]}|{n[1]}" not in done_extra]
        if extra:
            print(f"\n録音が見つからなかった {len(extra)} 件を、Wikidata と Wiktionary から探します。")
        for idx, (ja, n) in enumerate(extra, 1):
            key = f"{n[3]}|{n[0]}|{n[1]}"
            label = f"[{idx}/{len(extra)}] {ja} {n[0]}"
            iso2, unique, en = meta.get(key, (None, False, ""))
            try:
                recs = process_extra(n, iso2, unique, en)
            except Exception as e:
                failed += 1
                print(f"{label}  … 取得できませんでした（{e}）。次回やり直します")
                continue
            cache[key] = recs
            done_extra.add(key)
            cache["__extra"] = sorted(done_extra)
            save_cache()
            print(f"{label}  … {len(recs)}件（{recs[0]['via']}）" if recs else f"{label}  … なし")
    except KeyboardInterrupt:
        print("\n中断しました。ここまでの結果で HTML を作ります。")

    try:
        make_tts(rows, cache, save_cache)
    except KeyboardInterrupt:
        print("\n中断しました。ここまでの結果で HTML を作ります。")

    cache["__v"] = 2
    save_cache()
    embed = {k: v for k, v in cache.items() if v and not k.startswith("__")}
    keys = {f"{n[3]}|{n[0]}|{n[1]}" for ja, n in rows}
    tts = {k: v for k, v in cache.get("__tts", {}).items() if k in keys and k not in embed}
    out = html.replace(MARKER, "let EMBED = " + json.dumps(embed, ensure_ascii=False) + ";")
    if MARKER_TTS in out:
        out = out.replace(MARKER_TTS, "let EMBED_TTS = " + json.dumps(tts, ensure_ascii=False) + ";")
    elif tts:
        print("※ この index.html は合成音声に対応していない版です。最新版に置き換えてください。")
    with open(dst, "w", encoding="utf-8") as fp:
        fp.write(out)
    mb = os.path.getsize(dst) / 1024 / 1024
    done_extra = set(cache.get("__extra", []))
    checked = sum(1 for ja, n in rows if (k := f"{n[3]}|{n[0]}|{n[1]}") in cache and (cache[k] or k in done_extra))
    print(f"\n人の声: {len(embed)} 件 ・ 合成音声: {len(tts)} 件 ・ 音なし: {len(rows) - len(embed) - len(tts)} 件（確認済み {checked}/{len(rows)} 件）")
    print(f"出力: {dst}  ({mb:.1f} MB)")
    if checked < len(rows):
        print(f"まだ {len(rows) - checked} 件が残っています。少し時間をおいて、もう一度 py fetch_voices.py を実行すると続きを取り込みます。")
    else:
        print("すべて完了しました。voices_cache.json は削除してかまいません。")


if __name__ == "__main__":
    main()
