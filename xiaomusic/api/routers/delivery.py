"""Authenticated internal delivery address issued by the online music service."""

import base64
import json

from fastapi import APIRouter, Query
from fastapi.responses import RedirectResponse

from xiaomusic.api.dependencies import log, xiaomusic

router = APIRouter()


@router.get("/api/proxy/plugin-url")
async def get_plugin_source_url(
    data: str = Query(..., description="json对象压缩的base64"),
):
    try:
        # 获取请求数据
        # 将Base64编码的URL解码为Json字符串
        json_str = base64.b64decode(data).decode("utf-8")
        # 将json字符串转换为json对象
        json_data = json.loads(json_str)
        # 调用公共函数处理
        media_source = await xiaomusic.online_music_service.get_media_source_url(
            json_data
        )
        if media_source and media_source.get("url"):
            source_url = media_source.get("url")
        else:
            source_url = xiaomusic.default_url()
        log.info(f"plugin-url {json_data} {source_url}")
        # 直接重定向到真实URL
        return RedirectResponse(url=source_url)
    except Exception as e:
        log.error(f"获取真实音乐URL失败: {e}")
        # 如果代理获取失败，重定向到原始URL
        source_url = xiaomusic.default_url()
        return RedirectResponse(url=source_url)
