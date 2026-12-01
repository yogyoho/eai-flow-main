"""容器内文件的进出：只做 tar 打包/解包。

选 tar 而不是 bind mount，是因为执行器本身跑在容器里（DooD）：它自己看到的
`/var/lib/...` 路径在宿主 daemon 上并不存在，`-v` 会把宿主上同名目录挂进沙箱。
走 `PUT/GET /containers/{id}/archive` 不需要任何宿主路径，运行结束随容器一起消失。
"""

from __future__ import annotations

import io
import tarfile


def tar_with_files(files: dict[str, bytes], *, uid: int = 65534, gid: int = 65534) -> bytes:
    """把 {相对路径: 内容} 打成 tar（供 PUT /archive?path=/work）。"""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for name, content in files.items():
            info = tarfile.TarInfo(name=name.lstrip("/"))
            info.size = len(content)
            info.mode = 0o644
            info.uid = uid
            info.gid = gid
            archive.addfile(info, io.BytesIO(content))
    return buffer.getvalue()


def tar_first_member(data: bytes) -> bytes | None:
    """取 tar 里第一个普通文件的内容（GET /archive 回来只会有一个成员）。"""
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as archive:
            for member in archive.getmembers():
                if not member.isfile():
                    continue
                handle = archive.extractfile(member)
                if handle is not None:
                    return handle.read()
    except tarfile.TarError:
        return None
    return None
