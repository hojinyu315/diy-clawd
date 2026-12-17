# diy-clawd

Claude Code 작업 상태를 화면에 떠 있는 캐릭터로 보여주는 macOS 데스크탑 도우미.

Claude Code의 공식 hook 기능과 macOS 네이티브 API(AppKit)만 사용해서 직접 설계하고 만들었다.

## 캐릭터 프롬프트 템플릿

새 캐릭터를 만들 때 쓰는 2단계 프롬프트. 포즈 묘사는 구체적으로 고정해야 결과가 안정적으로 나온다 (추상적인 "상태명"만 주면 AI가 뭘 그려야 할지 몰라서 결과가 들쭉날쭉해짐).

**1단계 — 캐릭터 디자인 1장 생성** (외형 묘사만 매번 바꿔서 사용):
```
A pastel-toned 3D clay figurine style character. [캐릭터 외형 묘사를 여기에 구체적으로 — 예: 의상 색, 머리 모양, 머리 위 소품 등].
Gentle closed-eye smiling expression with round rosy blush on the cheeks.
The character stands floating on a glossy rounded gradient blob base.
Soft solid pastel gradient background. Smooth glossy figurine texture,
full body front view, minimal cute character design.
```

**2단계 — 6포즈 시트 생성** (1단계 결과 이미지를 참고로 첨부, 포즈 묘사는 고정):
```
Using the attached character as the EXACT reference (keep the same character,
same colors, same style), draw this SAME character in 6 poses arranged in a
3x2 grid on a flat solid pastel background.

The 6 poses:
1) idle — standing or sitting calmly, facing front
2) thinking — head tilted, with a question mark "?"
3) working — typing busily on a small keyboard or laptop
4) happy — cheerful and excited with sparkles
5) surprised — looking up alert with an exclamation mark "!"
6) sleeping — curled up asleep with "Zzz"

Keep the character design, size, and art style IDENTICAL across all 6.
Solid flat background (easy to remove later). NO text, NO labels, NO words.
```

6개 포즈는 이 프로젝트가 실제로 쓰는 상태(idle/thinking/working/done/notify/sleeping)와 1:1로 맞춘 것. 처음엔 8포즈(worried, waking 포함)로 만들었다가 실제로 쓴 건 6개뿐이라, 필요한 포즈만 정확히 요청하도록 줄였다. 나중에 다른 상태가 더 필요해지면 그때 포즈를 추가하면 된다.

배경 제거는 Photoroom 같은 전문 도구를 쓰는 게 직접 색 거리로 지우는 것보다 훨씬 깨끗하게 나온다 (헤일로·구멍 문제 없음).

## 기능

- **상태별 캐릭터 애니메이션**: idle(대기) / thinking(생각 중) / working(작업 중) / done(완료) / notify(확인 필요) / sleeping(수면), 6가지 상태를 자체 제작한 캐릭터 일러스트로 표시. 부드러운 움직임을 위해 상태당 240~288프레임 사용
- **확인이 필요할 때 알려줌**: Claude Code가 권한을 묻거나(`PermissionRequest`) 알림을 보내면(`Notification`) 캐릭터가 느낌표(notify) 상태로 바뀌어서 알려줌. 실제 허용/거부 결정은 항상 Claude Code 자체 화면(터미널/채팅)에서 함
- **3분 무활동 시 자동으로 잠듦**: 아무 hook 이벤트도 없이 3분이 지나면 sleeping 상태로 자동 전환, 다시 이벤트가 오면 즉시 깨어남
- **투명 배경 + 항상 위에 표시**: 다른 창을 가리지 않고 화면 위에 항상 떠 있음
- **드래그로 위치 이동**: 캐릭터를 클릭한 채로 끌어서 원하는 위치로 이동
- **숨기기 / 다시 보이기**: 캐릭터에 마우스를 올리면 오른쪽 위에 `−` 버튼이 나타나고, 누르면 캐릭터가 사라짐. 메뉴바의 캐릭터 얼굴 아이콘을 눌러 "캐릭터 보이기"로 언제든 복구. 숨겨둔 동안에도 메뉴바 아이콘이 현재 상태(작업 중/확인 필요 등)에 맞춰 바뀌므로 상태는 계속 확인 가능. 확인이 필요한(notify) 상태가 되면 숨겨뒀어도 자동으로 다시 나타남
- **로그인 시 자동 실행 + 자동 복구**: launchd(LaunchAgent)로 등록되어 있어 로그인하면 자동으로 뜨고, 앱이 죽어도(KeepAlive) 자동으로 다시 살아남

## 구조

```
diy-clawd/
├── hook.py                 # Claude Code의 command hook들이 호출하는 스크립트
│                            # (이벤트 → 상태 매핑 후 state.txt 기록)
├── watcher_native.py        # 메인 앱 — AppKit으로 캐릭터 창을 띄우고,
│                            # state.txt를 주기적으로 읽어 애니메이션 갱신
├── state.txt                 # hook.py가 쓰고 watcher_native.py가 읽는 상태 파일 (상태 이름 한 줄)
├── assets_frames/            # 상태별 애니메이션 프레임 (state명/000.png, 001.png, ...)
├── character_src/            # 프레임을 만드는 원본 캐릭터 이미지
├── tools/make_frames.py      # 원본 이미지 한 장 → 6가지 상태 애니메이션 생성
└── venv/                     # Pillow, PyObjC가 설치된 전용 가상환경

~/Library/LaunchAgents/com.hojin.diyclawd.plist   # 로그인 자동 실행 + 자동 재시작 설정
```

### 동작 방식

1. Claude Code가 `SessionStart`, `UserPromptSubmit`, `PreToolUse`, `PostToolUse`, `Stop`, `Notification`, `PermissionRequest` 같은 [공식 hook 이벤트](https://code.claude.com/docs/en/hooks)가 발생할 때마다 `hook.py`를 실행
2. `hook.py`는 stdin으로 받은 이벤트 정보를 보고 상태를 정해 `state.txt`에 기록
3. `watcher_native.py`는 0.3초마다 `state.txt`를 확인해서, 바뀌었으면 그 상태에 맞는 캐릭터 애니메이션으로 전환. notify는 시간이 지나도 자동으로 안 풀리고, 사용자가 Claude Code 화면에서 실제로 답해서 다음 이벤트(도구 실행 등)가 발생할 때까지 유지됨
4. `PermissionRequest`에 대해 `hook.py`는 아무 결정도 내리지 않고 그냥 종료한다 — 그러면 Claude Code는 평소대로 자기 화면(터미널/채팅)에 허용/거부 프롬프트를 띄운다. 우리 앱은 그 사실을 알아채고 캐릭터만 반응시킬 뿐, 결정 자체에는 끼어들지 않는다

## 캐릭터 에셋

- 지금 캐릭터는 파란 동글이 (분홍 귀, 큰 눈). 원본 이미지 한 장(`character_src/blue_blob.png`)에서 `tools/make_frames.py`로 6가지 상태 애니메이션을 전부 만든다
  - 흰 배경을 가장자리부터 지워 투명하게 만들고, 눈 자리를 주변 피부색으로 메운 뒤 감은 눈(깜빡임/웃음/잠)과 아래를 보는 눈을 따로 그림
  - idle: 살짝 둥실거리며 가끔 깜빡임 / thinking: 고개 갸웃 + "?" / working: 노트북 화면을 내려다보며 작업 (화면은 캐릭터 쪽, 우리는 뚜껑 뒷면을 봄) / done: 눈웃음 + 점프 + 반짝이 / notify: 흔들림 + 빨간 "!" / sleeping: 눈 감고 숨쉬기 + "z"
  - 다시 만들기: `./venv/bin/pip install pillow` 후 `./venv/bin/python3 tools/make_frames.py character_src/blue_blob.png assets_frames` (특정 상태만: 끝에 `working,idle`처럼 추가)
  - 눈 위치 좌표(`EYES`, `EYE_SHAPES`)는 이 원본 이미지 기준이라, 다른 이미지를 쓰면 그 값부터 맞춰야 함
- 창 크기는 캐릭터가 동그래서 120×120pt(에셋은 2배인 240×240px), 메뉴바 아이콘은 프레임 전체를 축소해서 사용
- 이전 캐릭터(Gemini로 만든 보라색 유니폼 + 닭다리 토퍼, Photoroom 배경 제거)는 git 기록의 첫 두 커밋에 남아 있음
- 작은 크기에서도 선명하게 보이도록 premultiplied alpha 방식으로 리사이즈하고, Retina 디스플레이 대응을 위해 2배 해상도로 제작 후 논리적 크기만 절반으로 지정

## 설치 / 실행

`~/Library/LaunchAgents/com.hojin.diyclawd.plist`에 LaunchAgent로 등록되어 있어, macOS 로그인 시 자동으로 실행되고 죽으면 자동 재시작된다.

```bash
# 상태 확인
launchctl print gui/$(id -u)/com.hojin.diyclawd

# 강제 재시작
launchctl kickstart -k gui/$(id -u)/com.hojin.diyclawd

# 수동 실행(디버깅용)
cd ~/diy-clawd
./venv/bin/python3 watcher_native.py
```

`~/.claude/settings.json`에 다음과 같이 hook이 등록되어 있어야 한다 (이미 등록됨, 전부 같은 `hook.py`를 가리킴):

```json
{
  "hooks": {
    "SessionStart": [{ "matcher": "", "hooks": [{ "type": "command", "command": "/usr/bin/python3 /Users/hojin/diy-clawd/hook.py", "async": true, "timeout": 5 }] }],
    "SessionEnd": [...동일...],
    "UserPromptSubmit": [...동일...],
    "PreToolUse": [...동일...],
    "PostToolUse": [...동일...],
    "Stop": [...동일...],
    "Notification": [...동일...],
    "PermissionRequest": [...동일...]
  }
}
```

## 알려진 한계 / 시행착오

- **원래는 권한 요청에 직접 허용/거부할 수 있는 미니 팝업창을 만들려고 했다.** 실제로 허용/거부 버튼, AskUserQuestion 선택지 표시, 동시 다발 요청 처리까지 구현했지만, **Claude Code 자체 화면(터미널/채팅)에서 답해도 우리 쪽 팝업에는 전달되지 않는 문제**를 끝내 해결하지 못했다. http 타입 hook, command 타입 hook, 연결 끊김 감지까지 시도했지만 Claude Code가 두 채널을 동기화해주지 않았다. 결국 "결정은 Claude Code 화면에서, 우리 앱은 알려주기만" 하는 단순한 구조로 되돌렸다.
- **세그멘테이션 폴트(메모리 이중 해제) 버그가 있었다.** (팝업 버전에서) 창을 닫을 때 `NSWindow`의 `setReleasedWhenClosed`를 설정하지 않아서 충돌(SIGSEGV)이 반복됐다 — `setReleasedWhenClosed_(False)`로 해결했던 경험.
- **이 hook은 매처가 ""(전체)라서, 이 도구를 사용하는 모든 Claude Code 세션(이 프로젝트를 만들 때 쓴 대화 세션 포함)에 똑같이 적용된다.** 특정 세션에만 적용되도록 범위를 좁히는 기능은 없음.
- **토큰 사용량 표시 기능은 만들었다가 제거했다.** transcript에서 토큰 수 자체는 정확히 읽어올 수 있었지만, 비교할 기준값(모델의 실제 컨텍스트 한도)을 어디서도 구할 방법이 없었다 — hook 입력, 환경변수, transcript, Claude Code CLI 어디에도 그 정보가 노출되지 않음. 틀린 추정치를 보여주는 것보다, 알 수 없는 값은 안 보여주는 게 맞다고 판단해 기능 자체를 뺐다.
