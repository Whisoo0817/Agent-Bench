"""Fixed strings the model sees. Set JOI_LANG=en for English spaces."""

import os

KO = {
    "turn": "이번 턴 {}",
    "wrap_up": " 추가 호출 없이 앞선 질문에 확인된 범위와 한계를 답하세요.",
    "errors": "이번 턴에 JS 오류가 3회 연속 발생했습니다.",
    "budget": "이번 턴의 JS 호출 한도에 도달했습니다.",
    "retry": "같은 코드를 반복하기 전에 ls()로 경로를 확인하고 read(path)로 데이터나 "
    "함수 사용법을 읽어 보세요. 함수는 api.함수명(...)으로 호출합니다.",
    "crash": "JS 실행기가 종료되었습니다. 작은 입력으로 다시 시도하세요.",
    "timeout": "실행 시간 초과",
    "code": "1~{}자 JS 코드가 필요합니다.",
    "argument": "js 호출에는 문자열 code가 필요합니다.",
    "file": "파일 없음. ls()로 경로를 확인하세요.",
    "recall": "사용할 수 없는 과거 출력입니다. 최근 ref나 도구 이력을 확인하세요.",
    "cut": "앞부분만 표시됨. 원본을 JS로 필터링하거나 집계하세요.",
}
EN = {
    "turn": "Turn {}",
    "wrap_up": " Answer now without further calls.",
    "errors": "JS failed too many times in a row.",
    "budget": "The limit of JS calls is reached.",
    "retry": "Do not repeat the same code. Check paths with ls() and read the function "
    "description with read(path). Call functions as api.name({...}).",
    "crash": "The JS process stopped. Try again with a smaller input.",
    "timeout": "Execution timed out",
    "code": "JS code of 1 to {} characters is required.",
    "argument": "The js call needs a string named code.",
    "file": "No such file. Check paths with ls().",
    "recall": "This earlier output is not available. Use a recent ref.",
    "cut": "Only the beginning is shown. Filter or aggregate in JS.",
}
TEXT = EN if os.environ.get("JOI_LANG") == "en" else KO
