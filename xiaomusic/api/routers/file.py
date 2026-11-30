"""Speaker-facing music, picture and proxy delivery routes."""

import asyncio
import base64
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import aiohttp
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from starlette.background import BackgroundTask

from xiaomusic.api import response as api_response
from xiaomusic.api.dependencies import config, log, strict_verification, xiaomusic
from xiaomusic.utils.music_utils import (
    convert_file_to_mp3,
    is_m4a,
    is_mp3,
    remove_id3_tags,
)

media_router = APIRouter()
proxy_security = HTTPBasic(auto_error=False)


def _encode_proxy_urlb64(url: str) -> str:
    return base64.urlsafe_b64encode(url.encode("utf-8")).decode("utf-8").rstrip("=")


def _decode_proxy_urlb64(urlb64: str) -> str:
    token = str(urlb64 or "").strip().replace(" ", "+")
    pad = (-len(token)) % 4
    if pad:
        token = f"{token}{'=' * pad}"
    try:
        data = base64.urlsafe_b64decode(token)
    except Exception:
        data = base64.b64decode(token)
    return data.decode("utf-8")


def _process_m3u8_content(m3u8_content: str, base_url: str, is_radio: bool) -> str:
    """处理 m3u8 文件内容，将资源 URL 替换为代理 URL

    Args:
        m3u8_content: m3u8 文件内容
        base_url: m3u8 文件的 URL（用于解析相对路径）
        is_radio: 是否为电台直播流

    Returns:
        str: 处理后的 m3u8 内容
    """
    from urllib.parse import urljoin

    lines = m3u8_content.split("\n")
    processed_lines = []

    for line in lines:
        stripped_line = line.strip()

        # 跳过注释行和空行
        if not stripped_line or stripped_line.startswith("#"):
            processed_lines.append(line)
            continue

        # 处理资源行（.ts、.m3u8 等）
        # 判断是否为 URL（包含协议或以 / 开头）
        if stripped_line.startswith(("http://", "https://", "/")):
            # 绝对 URL，直接使用
            resource_url = stripped_line
        else:
            # 相对 URL，需要拼接
            resource_url = urljoin(base_url, stripped_line)

        # 将资源 URL 替换为代理 URL，使用路径参数方式
        urlb64 = _encode_proxy_urlb64(resource_url)
        proxy_type = "radio" if is_radio else "music"
        proxy_url = f"/proxy/{proxy_type}?urlb64={urlb64}"

        processed_lines.append(proxy_url)

    return "\n".join(processed_lines)


def safe_redirect(url):
    """安全重定向"""
    url = url.replace("\\", "")
    if not urlparse(url).netloc and not urlparse(url).scheme:
        log.debug(f"redirect to {url}")
        return RedirectResponse(url=url)
    return None


def _legacy_link_auth_removed_response() -> JSONResponse:
    log.warning(
        "legacy_link_auth_removed: migrate to HTTP Basic + HTTP_AUTH_HASH or auth runtime"
    )
    return api_response.fail(
        "E_LEGACY_LINK_AUTH_REMOVED",
        "旧版 key/code 鉴权已移除，请使用 HTTP Basic + HTTP_AUTH_HASH 或认证运行时登录",
        http_status=410,
    )


def _resolve_media_file(root: str, relative_path: str) -> Path:
    """Resolve a media path without prefix or symlink traversal."""
    root_path = Path(root).resolve()
    candidate = (root_path / relative_path).resolve()
    try:
        candidate.relative_to(root_path)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="File not found") from exc
    if not candidate.exists():
        raise HTTPException(status_code=404, detail="File not found")
    return candidate


@media_router.get("/music/{file_path:path}")
async def music_file(request: Request, file_path: str, key: str = "", code: str = ""):
    """音乐文件访问"""
    if key or code:
        return _legacy_link_auth_removed_response()

    absolute_file_path = _resolve_media_file(config.music_path, file_path)

    # 移除MP3 ID3 v2标签和填充
    if config.remove_id3tag and is_mp3(file_path):
        log.info(f"remove_id3tag:{config.remove_id3tag}, is_mp3:True ")
        temp_mp3_file = remove_id3_tags(str(absolute_file_path), config)
        if temp_mp3_file:
            log.info(f"ID3 tag removed {absolute_file_path} to {temp_mp3_file}")
            redirect = safe_redirect(f"/music/{temp_mp3_file}")
            if redirect:
                return redirect
        else:
            log.info(f"No ID3 tag remove needed: {absolute_file_path}")

    force_convert_m4a = is_m4a(file_path)
    if force_convert_m4a or (config.convert_to_mp3 and not is_mp3(file_path)):
        temp_mp3_file = convert_file_to_mp3(str(absolute_file_path), config)
        if temp_mp3_file:
            if force_convert_m4a:
                log.info(f"M4A auto converted: {absolute_file_path} to {temp_mp3_file}")
            else:
                log.info(f"Converted file: {absolute_file_path} to {temp_mp3_file}")
            redirect = safe_redirect(f"/music/{temp_mp3_file}")
            if redirect:
                return redirect
        else:
            log.warning(f"Failed to convert file to MP3 format: {absolute_file_path}")

    return FileResponse(str(absolute_file_path))


@media_router.options("/music/{file_path:path}")
async def music_options():
    """音乐文件 OPTIONS"""
    headers = {
        "Accept-Ranges": "bytes",
    }
    return Response(headers=headers)


@media_router.get("/picture/{file_path:path}")
async def get_picture(request: Request, file_path: str, key: str = "", code: str = ""):
    """图片文件访问"""
    if key or code:
        return _legacy_link_auth_removed_response()

    absolute_file_path = _resolve_media_file(config.picture_cache_path, file_path)

    return FileResponse(str(absolute_file_path))


def _authorize_proxy_request(
    urlb64: str,
    credentials: HTTPBasicCredentials | None,
) -> None:
    """Require Basic auth for legacy proxy URLs when auth is enabled."""
    if str(urlb64 or "").startswith("t.") or config.disable_httpauth:
        return
    if credentials is None:
        raise HTTPException(
            status_code=401,
            detail="Authentication required for legacy proxy URLs",
            headers={"WWW-Authenticate": "Basic"},
        )
    strict_verification(credentials)


async def _proxy_handler(urlb64: str, is_radio: bool):
    """代理处理核心逻辑

    Args:
        urlb64: Base64编码的URL
        is_radio: 是否为电台直播流

    Returns:
        Response: 代理响应
    """
    try:
        token = str(urlb64 or "")
        if token.startswith("t."):
            url = xiaomusic.music_library.resolve_proxy_url_token(token[2:])
            if not url:
                raise ValueError("proxy token invalid or expired")
        else:
            # 兼容旧格式: Base64编码URL
            url = _decode_proxy_urlb64(urlb64)
        print(f"解码后的代理请求: {url}")
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Base64解码失败: {str(e)}") from e

    def _redact_url(u: str) -> str:
        try:
            parsed = urlparse(u)
            q = parse_qs(parsed.query, keep_blank_values=True)
            for k in list(q.keys()):
                if k.lower() in ("api_key", "x-emby-token", "token", "access_token"):
                    q[k] = ["***"]
            redacted_query = urlencode(q, doseq=True)
            return parsed._replace(query=redacted_query).geturl()
        except Exception:
            return u

    log.info(f"代理请求: {_redact_url(url)}")

    parsed_url, url = xiaomusic.music_library.expand_self_url(url)
    log.info(f"链接处理后 ${parsed_url}")
    if not parsed_url.scheme or not parsed_url.netloc:
        invalid_url_exc = ValueError("URL缺少协议或域名")
        raise HTTPException(
            status_code=400, detail="无效的URL格式"
        ) from invalid_url_exc

    # 直播流使用更长的超时时间（24小时），普通文件使用10分钟
    timeout_seconds = 86400 if is_radio else 600
    log.info(
        f"代理模式: {'电台直播流' if is_radio else '普通文件'}, 超时时间: {timeout_seconds}秒"
    )

    session = aiohttp.ClientSession(
        timeout=aiohttp.ClientTimeout(total=timeout_seconds, sock_read=300),
        connector=aiohttp.TCPConnector(ssl=True),
    )

    # 复用经过验证的请求头配置
    def gen_headers(parsed_url):
        headers = {
            "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
            "accept-language": "zh-CN,zh;q=0.9,en;q=0.8",
            "cache-control": "no-cache",
            "pragma": "no-cache",
            "priority": "u=0, i",
            "sec-ch-ua": '"Google Chrome";v="143", "Chromium";v="143", "Not A(Brand";v="24"',
            "sec-ch-ua-mobile": "?0",
            "sec-ch-ua-platform": '"macOS"',
            "sec-fetch-dest": "document",
            "sec-fetch-mode": "navigate",
            "sec-fetch-site": "none",
            "sec-fetch-user": "?1",
            "upgrade-insecure-requests": "1",
            "user-agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36",
        }
        if parsed_url.netloc == config.get_self_netloc():
            headers["Authorization"] = config.get_basic_auth()
        return headers

    async def close_session():
        if not session.closed:
            await session.close()

    try:
        # 复用download_file中的请求逻辑
        headers = gen_headers(parsed_url)
        resp = await session.get(url, headers=headers, allow_redirects=True)

        log.info(f"proxy status: {resp.status}")
        if resp.status not in (200, 206):
            await close_session()
            status_exc = ValueError(f"服务器返回状态码: {resp.status}")
            raise HTTPException(
                status_code=resp.status, detail=f"下载失败，状态码: {resp.status}"
            ) from status_exc

        # 提取文件名，根据URL扩展名智能判断
        filename = parsed_url.path.split("/")[-1].split("?")[0]
        content_type = resp.headers.get("Content-Type", "").lower()

        # 判断是否为 m3u8 文件
        is_m3u8 = (
            url.lower().endswith(".m3u8")
            or "mpegurl" in content_type
            or "m3u8" in content_type
        )

        if not filename:
            # 根据URL扩展名或Content-Type设置默认文件名
            path_lower = parsed_url.path.lower()
            if path_lower.endswith(".m3u8") or is_m3u8:
                filename = "stream.m3u8"
            elif path_lower.endswith(".m3u"):
                filename = "stream.m3u"
            else:
                filename = "output.mp3"

        # 如果是 m3u8 文件，需要处理内容，将相对路径替换为代理 URL
        if is_m3u8:
            try:
                # 读取完整的 m3u8 内容
                m3u8_content = await resp.text()
                await close_session()

                # 处理 m3u8 内容，替换资源 URL
                processed_content = _process_m3u8_content(m3u8_content, url, is_radio)

                # 返回处理后的内容
                return Response(
                    content=processed_content,
                    media_type="application/vnd.apple.mpegurl",
                    headers={"Content-Disposition": f'inline; filename="{filename}"'},
                )
            except Exception as e:
                log.exception(f"处理 m3u8 文件失败: {e}")
                # 失败时返回原始内容
                await close_session()
                raise

        # 非 m3u8 文件，使用流式传输
        async def stream_generator():
            try:
                async for data in resp.content.iter_chunked(4096):
                    yield data
            finally:
                await close_session()

        return StreamingResponse(
            stream_generator(),
            media_type=resp.headers.get("Content-Type", "audio/mpeg"),
            headers={"Content-Disposition": f'inline; filename="{filename}"'},
            background=BackgroundTask(close_session),
        )

    except aiohttp.ClientConnectionError as e:
        await close_session()
        raise HTTPException(status_code=502, detail=f"连接错误: {str(e)}") from e
    except asyncio.TimeoutError as e:
        await close_session()
        raise HTTPException(status_code=504, detail="下载超时") from e
    except Exception as e:
        await close_session()
        raise HTTPException(status_code=500, detail=f"发生错误: {str(e)}") from e


@media_router.get("/proxy/{type}", summary="类型化代理接口")
async def proxy_with_type(
    type: str,
    urlb64: str,
    credentials: HTTPBasicCredentials | None = Depends(proxy_security),
):
    """支持路径参数的代理接口

    Args:
        type: 类型，music 或 radio
        urlb64: Base64编码的URL
    """
    if type not in ("music", "radio"):
        raise HTTPException(status_code=400, detail="type 参数必须是 music 或 radio")

    _authorize_proxy_request(urlb64, credentials)
    is_radio = type == "radio"
    return await _proxy_handler(urlb64, is_radio=is_radio)


@media_router.get("/proxy", summary="基于正常下载逻辑的代理接口")
async def proxy(
    urlb64: str,
    credentials: HTTPBasicCredentials | None = Depends(proxy_security),
):
    """代理接口（向后兼容）

    Args:
        urlb64: Base64编码的URL
    """
    _authorize_proxy_request(urlb64, credentials)
    return await _proxy_handler(urlb64, is_radio=False)
