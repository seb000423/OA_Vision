"""승인된 내장 도구 등록부 (개발계획 6장: 처음에는 정적으로 등록, entry points 탐색은 나중에)."""

from onevision.engine.recipe import Registry
from onevision.tools.coverage import Coverage
from onevision.tools.locate import ImageAlign
from onevision.tools.preprocess import Gray

# 새 프로그램 (OA_Vision_1): 현장에서 쓰는 도포 덮임 비율 검사의 세 단계만 (gray → image_align → coverage).
# 다른 도구는 지웠다 (12/14 사용자 결정: 안 쓰는 코드는 지움). 레시피에 다른 도구가 있으면 레시피 읽기 실패로 알림.
BUILTIN: Registry = {tool.spec.tool_type_id: tool for tool in (Gray, ImageAlign, Coverage)}
