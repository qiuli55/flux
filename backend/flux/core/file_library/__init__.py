"""只读文件库（R7）：索引用户上传与 Agent 投递的文档 / 媒体。"""

from flux.core.file_library.service import (
    FileLibraryService,
    index_file,
    is_library_file,
    library_kind,
)

__all__ = ["FileLibraryService", "index_file", "is_library_file", "library_kind"]
