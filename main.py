import asyncio, time, httpx, yt_dlp
from pathlib import Path
from aiohttp import web

YDL_S = {"quiet": True, "no_warnings": True, "extract_flat": "in_playlist", "noplaylist": True, "socket_timeout": 20}
YDL_A = {"quiet": True, "no_warnings": True, "format": "bestaudio[ext=m4a][protocol^=http]/bestaudio[protocol^=http]", "noplaylist": True, "socket_timeout": 12, "extractor_args": {"youtube": {"player_client": ["ios", "android_vr"]}}}
YDL_SC = {"quiet": True, "no_warnings": True, "format": "bestaudio[protocol^=http]/best[protocol^=http]", "noplaylist": True, "socket_timeout": 15}
CORS = {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Methods": "GET, OPTIONS", "Access-Control-Allow-Headers": "*"}
SC, AC, META = {}, {}, {}
IMG_HOST = "https://" + chr(105) + ".ytimg.com"

def get_search(q):
    with yt_dlp.YoutubeDL(YDL_S) as y:
        info = y.extract_info(f"ytsearch6:{q}", download=False)
        res = []
        for e in (info.get("entries") or []):
            if e:
                vid = e.get("id")
                item = {"video_id": vid, "title": e.get("title") or "Track", "uploader": e.get("uploader") or "Artist", "duration": e.get("duration") or 0, "thumbnail": f"/img/{vid}" if vid else ""}
                if vid: META[vid] = item
                res.append(item)
        return res

def get_audio(vid, title=""):
    u = "https://youtube.com" + "/watch?v=" + vid
    try:
        with yt_dlp.YoutubeDL(YDL_A) as y:
            i = y.extract_info(u, download=False)
            if i and i.get("url") and "m3u8" not in i.get("url", ""):
                return (i.get("url"), "audio/mp4" if i.get("ext") == "m4a" else "audio/webm")
    except Exception:
        pass
    q = title or META.get(vid, {}).get("title") or vid
    try:
        with yt_dlp.YoutubeDL(YDL_SC) as y:
            i = y.extract_info(f"scsearch1:{q}", download=False)
            entries = i.get("entries") or []
            if entries and entries[0].get("url") and "m3u8" not in entries[0].get("url", ""):
                return (entries[0]["url"], "audio/mpeg")
    except Exception:
        pass
    return (None, None)

async def search(req):
    q = req.query.get("q", "").strip()
    if not q: return web.json_response({"results": []}, headers=CORS)
    if q.lower() in SC and time.time() - SC[q.lower()][0] < 1800:
        return web.json_response({"results": SC[q.lower()][1]}, headers=CORS)
    r = await asyncio.get_event_loop().run_in_executor(None, get_search, q)
    if r: SC[q.lower()] = (time.time(), r)
    return web.json_response({"results": r}, headers=CORS)

async def img(req):
    vid = req.match_info.get("video_id", "")
    u = f"{IMG_HOST}/vi/{vid}/hqdefault.jpg"
    async with httpx.AsyncClient(timeout=10.0) as c:
        r = await c.get(u)
        if r.status_code == 200:
            return web.Response(body=r.content, content_type="image/jpeg", headers={**CORS, "Cache-Control": "max-age=86400"})
    return web.Response(status=404)

async def stream(req):
    vid = req.match_info.get("video_id", "")
    title = req.query.get("title", "")
    if vid in AC and time.time() - AC[vid][0] < 1800:
        url, mime = AC[vid][1]
    else:
        url, mime = await asyncio.get_event_loop().run_in_executor(None, get_audio, vid, title)
        if url: AC[vid] = (time.time(), (url, mime))
    if not url:
        return web.Response(status=404, headers=CORS)
    resp = web.StreamResponse(status=200, headers={**CORS, "Content-Type": mime or "audio/mpeg", "Cache-Control": "no-cache"})
    try:
        await resp.prepare(req)
        h = {"User-Agent": "Mozilla/5.0"}
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as c:
            async with c.stream("GET", url, headers=h) as up:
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
app.router.add_get("/stream/{video_id}", stream)
app.router.add_get("/api/lyrics", lyrics)
web.run_app(app, host="0.0.0.0", port=int(__import__("os").environ.get("PORT", 8000)))
