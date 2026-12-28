import asyncio, time, urllib.parse, httpx, yt_dlp
from pathlib import Path
from aiohttp import web

YDL_SC_S = {"quiet": True, "no_warnings": True, "extract_flat": "in_playlist", "noplaylist": True, "socket_timeout": 15}
YDL_SC_A = {"quiet": True, "no_warnings": True, "format": "bestaudio/best", "noplaylist": True, "socket_timeout": 15}
CORS = {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Methods": "GET, OPTIONS", "Access-Control-Allow-Headers": "*"}
SC, AC, META = {}, {}, {}
HOST = "https://bm-bloommusik." + "onrender.com"

def sc_search(q):
    with yt_dlp.YoutubeDL(YDL_SC_S) as y:
        info = y.extract_info(f"scsearch10:{q}", download=False)
        res = []
        for e in (info.get("entries") or []):
            if e and e.get("url"):
                vid = str(e.get("id") or abs(hash(e["url"])))
                th = e.get("thumbnail") or ""
                if not th and e.get("thumbnails"):
                    th = e["thumbnails"][-1].get("url", "")
                if th:
                    th = th.replace("-large.", "-t500x500.")
                META[vid] = (e["url"], th, e.get("title") or q)
                res.append({
                    "video_id": vid,
                    "title": e.get("title") or "Track",
                    "uploader": e.get("uploader") or "Artist",
                    "duration": e.get("duration") or 0,
                    "thumbnail": f"/img/{vid}"
                })
        return res

def sc_audio(vid, title=""):
    target = META.get(vid, ("", "", ""))[0] or f"scsearch1:{title or vid}"
    with yt_dlp.YoutubeDL(YDL_SC_A) as y:
        i = y.extract_info(target, download=False)
        if "entries" in i:
            entries = i.get("entries") or []
            i = entries[0] if entries else {}
        formats = i.get("formats") or []
        for f in formats:
            u = f.get("url", "")
            if u and "m3u8" not in u and ("mp3" in f.get("format_id", "") or f.get("ext") == "mp3"):
                return (u, "mp3")
        for f in formats:
            u = f.get("url", "")
            if u and "m3u8" in u:
                return (u, "hls")
        u = i.get("url", "")
        if u:
            return (u, "hls" if "m3u8" in u else "mp3")
    return (None, None)

async def search(req):
    q = req.query.get("q", "").strip()
    if not q: return web.json_response({"results": []}, headers=CORS)
    if q.lower() in SC and time.time() - SC[q.lower()][0] < 1800:
        return web.json_response({"results": SC[q.lower()][1]}, headers=CORS)
    r = await asyncio.get_event_loop().run_in_executor(None, sc_search, q)
    if r: SC[q.lower()] = (time.time(), r)
    return web.json_response({"results": r}, headers=CORS)

async def img(req):
    vid = req.match_info.get("video_id", "")
    u = META.get(vid, ("", "", ""))[1]
    if u:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as c:
            r = await c.get(u)
            if r.status_code == 200:
                return web.Response(body=r.content, content_type="image/jpeg", headers={**CORS, "Cache-Control": "max-age=86400"})
    return web.Response(status=404)

async def track_info(req):
    vid = req.match_info.get("video_id", "")
    title = req.query.get("title", "")
    if vid in AC and time.time() - AC[vid][0] < 1800:
        url, kind = AC[vid][1]
    else:
        url, kind = await asyncio.get_event_loop().run_in_executor(None, sc_audio, vid, title)
        if url: AC[vid] = (time.time(), (url, kind))
    if not url:
        return web.json_response({"ok": False}, status=404, headers=CORS)
    play_url = f"/hls?u={urllib.parse.quote(url, safe='')}" if kind == "hls" else f"/proxy?u={urllib.parse.quote(url, safe='')}"
    return web.json_response({"ok": True, "kind": kind, "url": play_url}, headers=CORS)

async def hls_proxy(req):
    raw_u = req.query.get("u", "")
    if not raw_u: return web.Response(status=400)
    async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as c:
        r = await c.get(raw_u, headers={"User-Agent": "Mozilla/5.0"})
        if r.status_code != 200: return web.Response(status=r.status_code)
        lines = []
        for line in r.text.splitlines():
            s = line.strip()
            if s and not s.startswith("#"):
                abs_u = urllib.parse.urljoin(raw_u, s)
                lines.append(f"{HOST}/proxy?u={urllib.parse.quote(abs_u, safe='')}")
            else:
                lines.append(line)
        return web.Response(text="\n".join(lines), content_type="application/vnd.apple.mpegurl", headers=CORS)

async def bin_proxy(req):
    raw_u = req.query.get("u", "")
    if not raw_u: return web.Response(status=400)
    resp = web.StreamResponse(status=200, headers={**CORS, "Cache-Control": "no-cache"})
    try:
        await resp.prepare(req)
        async with httpx.AsyncClient(timeout=25.0, follow_redirects=True) as c:
            async with c.stream("GET", raw_u, headers={"User-Agent": "Mozilla/5.0"}) as up:
                async for chunk in up.aiter_bytes(65536):
                    await resp.write(chunk)
        await resp.write_eof()
    except Exception:
        pass
    return resp

async def lyrics(req):
    t, a = req.query.get("title", ""), req.query.get("artist", "")
    lrc = "https://lrclib.net"
    async with httpx.AsyncClient(timeout=10.0) as c:
        r = await c.get(f"{lrc}/api/search", params={"q": f"{a} {t}"})
        if r.status_code == 200 and r.json():
            f = r.json()[0]
            return web.json_response({"found": True, "synced": f.get("syncedLyrics"), "plain": f.get("plainLyrics")}, headers=CORS)
    return web.json_response({"found": False}, headers=CORS)

async def index(req):
    p = Path(__file__).parent / "index.html"
    return web.FileResponse(p) if p.exists() else web.Response(text="No index.html", status=404)

app = web.Application()
app.router.add_get("/", index)
app.router.add_get("/api/search", search)
app.router.add_get("/img/{video_id}", img)
app.router.add_get("/api/track/{video_id}", track_info)
app.router.add_get("/hls", hls_proxy)
app.router.add_get("/proxy", bin_proxy)
app.router.add_get("/api/lyrics", lyrics)
web.run_app(app, host="0.0.0.0", port=int(__import__("os").environ.get("PORT", 8000)))

