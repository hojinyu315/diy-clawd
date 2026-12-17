#!/usr/bin/env python3
import os

import objc
from AppKit import (
    NSApplication,
    NSApplicationActivationPolicyAccessory,
    NSWindow,
    NSBackingStoreBuffered,
    NSWindowStyleMaskBorderless,
    NSColor,
    NSImage,
    NSImageView,
    NSImageScaleNone,
    NSScreen,
    NSFloatingWindowLevel,
    NSMakeRect,
    NSEvent,
    NSView,
    NSBezierPath,
    NSTrackingArea,
    NSTrackingMouseEnteredAndExited,
    NSTrackingActiveAlways,
    NSTrackingInVisibleRect,
    NSStatusBar,
    NSSquareStatusItemLength,
    NSMenu,
    NSMenuItem,
    NSCompositingOperationSourceOver,
)
from Foundation import NSObject, NSTimer

STATE_DIR = os.path.expanduser("~/diy-clawd")
STATE_FILE = os.path.join(STATE_DIR, "state.txt")
ASSETS_DIR = os.path.join(STATE_DIR, "assets_frames")

STATES = ["idle", "thinking", "working", "done", "notify", "sleeping"]
STATE_LABELS = {
    "idle": "대기 중",
    "thinking": "생각 중",
    "working": "작업 중",
    "done": "완료",
    "notify": "확인 필요",
    "sleeping": "자는 중",
}
AUTO_REVERT_SECONDS = {"done": 5}
# 이 상태가 되면 숨겨둔 캐릭터도 자동으로 다시 나타남 (권한 요청 등 사용자가 응답해야 하는 경우)
AUTO_SHOW_STATES = {"notify"}
SLEEP_TIMEOUT_SECONDS = 180
POLL_SECONDS = 0.3
ANIM_TICK_SECONDS = 0.02
CHAR_W = 120
CHAR_H = 120
MIN_BTN_SIZE = 18
STATUS_ICON_SIZE = 18
# 메뉴바 아이콘은 캐릭터 상단(머리+토퍼)만 잘라서 사용 — 전신을 18pt로 줄이면 알아볼 수 없음
STATUS_ICON_CROP_RATIO = 1.0


def load_frames(state: str):
    state_dir = os.path.join(ASSETS_DIR, state)
    frame_files = sorted(f for f in os.listdir(state_dir) if f.endswith(".png"))
    try:
        with open(os.path.join(state_dir, "duration.txt")) as f:
            duration = int(f.read().strip()) / 1000.0
    except OSError:
        duration = 0.1

    images = []
    for fname in frame_files:
        img = NSImage.alloc().initByReferencingFile_(os.path.join(state_dir, fname))
        # 에셋은 2x(레티나) 픽셀로 만들었으니, 논리적 표시 크기는 CHAR_W/CHAR_H로 지정
        img.setSize_((CHAR_W, CHAR_H))
        images.append(img)
    return images, duration


def make_status_icon(frame_img):
    """캐릭터 프레임의 상단 부분만 잘라 메뉴바용 정사각 아이콘으로 만든다."""
    crop_h = CHAR_H * STATUS_ICON_CROP_RATIO
    from_rect = NSMakeRect(0, CHAR_H - crop_h, CHAR_W, crop_h)
    dst_w = STATUS_ICON_SIZE * CHAR_W / crop_h
    dst_rect = NSMakeRect((STATUS_ICON_SIZE - dst_w) / 2, 0, dst_w, STATUS_ICON_SIZE)

    def draw(rect):
        frame_img.drawInRect_fromRect_operation_fraction_(
            dst_rect, from_rect, NSCompositingOperationSourceOver, 1.0
        )
        return True

    # drawingHandler 방식은 표시되는 화면 배율(레티나)에 맞춰 그때그때 그려주므로 흐려지지 않음
    return NSImage.imageWithSize_flipped_drawingHandler_(
        (STATUS_ICON_SIZE, STATUS_ICON_SIZE), False, draw
    )


class DraggableImageView(NSImageView):
    def mouseDown_(self, event):
        self.initial_location = event.locationInWindow()

    def mouseDragged_(self, event):
        screen_point = NSEvent.mouseLocation()
        new_origin = (
            screen_point.x - self.initial_location.x,
            screen_point.y - self.initial_location.y,
        )
        self.window().setFrameOrigin_(new_origin)


class MinimizeButton(NSView):
    """캐릭터 위에 마우스를 올리면 나타나는 작은 '−' 버튼. 누르면 캐릭터 창을 숨긴다."""

    def drawRect_(self, rect):
        bounds = self.bounds()
        NSColor.colorWithCalibratedWhite_alpha_(0.15, 0.75).setFill()
        NSBezierPath.bezierPathWithOvalInRect_(bounds).fill()

        NSColor.whiteColor().setStroke()
        line = NSBezierPath.bezierPath()
        line.setLineWidth_(2.0)
        cy = bounds.size.height / 2
        line.moveToPoint_((5, cy))
        line.lineToPoint_((bounds.size.width - 5, cy))
        line.stroke()

    def mouseDown_(self, event):
        # 여기서 이벤트를 소비해야 버튼 클릭이 캐릭터 드래그로 이어지지 않음
        pass

    def mouseUp_(self, event):
        self.controller.hideCharacter_(None)


class HoverContainerView(NSView):
    """마우스 진입/이탈을 감지해 최소화 버튼을 보였다 숨겼다 하는 컨테이너."""

    def updateTrackingAreas(self):
        for area in list(self.trackingAreas()):
            self.removeTrackingArea_(area)
        area = NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
            self.bounds(),
            NSTrackingMouseEnteredAndExited
            | NSTrackingActiveAlways
            | NSTrackingInVisibleRect,
            self,
            None,
        )
        self.addTrackingArea_(area)
        objc.super(HoverContainerView, self).updateTrackingAreas()

    def mouseEntered_(self, event):
        self.minimize_button.setHidden_(False)

    def mouseExited_(self, event):
        self.minimize_button.setHidden_(True)


class AppController(NSObject):
    def init(self):
        self = objc.super(AppController, self).init()
        if self is None:
            return None

        self.frames_cache = {s: load_frames(s) for s in STATES}
        self.status_icons = {s: make_status_icon(self.frames_cache[s][0][0]) for s in STATES}
        self.current_state = "idle"
        self.frame_idx = 0
        self.last_mtime = None
        self.last_activity_at = None
        self.state_changed_at = 0.0
        self.is_hidden = False

        screen = NSScreen.mainScreen().frame()
        x = screen.size.width - CHAR_W - 40
        y = 100
        rect = NSMakeRect(x, y, CHAR_W, CHAR_H)

        self.window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            rect, NSWindowStyleMaskBorderless, NSBackingStoreBuffered, False
        )
        self.window.setReleasedWhenClosed_(False)
        self.window.setOpaque_(False)
        self.window.setBackgroundColor_(NSColor.clearColor())
        self.window.setLevel_(NSFloatingWindowLevel)
        self.window.setHasShadow_(False)
        self.window.setIgnoresMouseEvents_(False)
        self.window.setMovableByWindowBackground_(True)

        container = HoverContainerView.alloc().initWithFrame_(
            NSMakeRect(0, 0, CHAR_W, CHAR_H)
        )

        self.image_view = DraggableImageView.alloc().initWithFrame_(
            NSMakeRect(0, 0, CHAR_W, CHAR_H)
        )
        # 이미지가 이미 최종 표시 크기로 만들어져 있어서, 런타임에 추가로 리사이즈하지 않음
        # (리사이즈 시 premultiplied alpha 처리가 안 되어 가장자리에 색 번짐이 생기는 문제 방지)
        self.image_view.setImageScaling_(NSImageScaleNone)
        container.addSubview_(self.image_view)

        # 오른쪽 위 구석 — 머리 위 토퍼(중앙)와 겹치지 않는 자리
        self.minimize_button = MinimizeButton.alloc().initWithFrame_(
            NSMakeRect(CHAR_W - MIN_BTN_SIZE, CHAR_H - MIN_BTN_SIZE, MIN_BTN_SIZE, MIN_BTN_SIZE)
        )
        self.minimize_button.controller = self
        self.minimize_button.setHidden_(True)
        container.addSubview_(self.minimize_button)
        container.minimize_button = self.minimize_button
        container.updateTrackingAreas()

        self.window.setContentView_(container)

        self.setup_status_item()
        self.set_state("idle", force=True)
        self.window.orderFrontRegardless()

        NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            POLL_SECONDS, self, "pollState:", None, True
        )
        self.anim_timer = (
            NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
                ANIM_TICK_SECONDS, self, "tick:", None, True
            )
        )
        self.next_advance_at = 0.0
        return self

    # ---- 메뉴바 아이콘 -------------------------------------------------

    def setup_status_item(self):
        # 캐릭터를 숨겨도 되돌릴 통로가 필요함 — Dock 아이콘이 없는 Accessory 앱이라 메뉴바가 그 역할
        self.status_item = NSStatusBar.systemStatusBar().statusItemWithLength_(
            NSSquareStatusItemLength
        )
        self.status_item.button().setImage_(self.status_icons["idle"])

        menu = NSMenu.alloc().init()
        self.state_menu_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
            "", None, ""
        )
        self.state_menu_item.setEnabled_(False)
        menu.addItem_(self.state_menu_item)
        menu.addItem_(NSMenuItem.separatorItem())

        self.toggle_menu_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
            "", "toggleCharacter:", ""
        )
        self.toggle_menu_item.setTarget_(self)
        menu.addItem_(self.toggle_menu_item)

        self.status_item.setMenu_(menu)
        self.refresh_menu()

    def refresh_menu(self):
        label = STATE_LABELS.get(self.current_state, self.current_state)
        self.state_menu_item.setTitle_(f"상태: {label}")
        self.toggle_menu_item.setTitle_("캐릭터 보이기" if self.is_hidden else "캐릭터 숨기기")

    def hideCharacter_(self, sender):
        self.window.orderOut_(None)
        self.minimize_button.setHidden_(True)
        self.is_hidden = True
        self.refresh_menu()

    def showCharacter_(self, sender):
        self.window.orderFrontRegardless()
        self.is_hidden = False
        self.refresh_menu()

    def toggleCharacter_(self, sender):
        if self.is_hidden:
            self.showCharacter_(sender)
        else:
            self.hideCharacter_(sender)

    # ---- 상태 / 애니메이션 ---------------------------------------------

    def set_state(self, state, force=False):
        if state not in self.frames_cache:
            return
        if state != self.current_state or force:
            self.current_state = state
            self.frame_idx = 0
            images, _ = self.frames_cache[self.current_state]
            self.image_view.setImage_(images[0])
            self.next_advance_at = 0.0
            self.status_item.button().setImage_(self.status_icons[state])
            if self.is_hidden and state in AUTO_SHOW_STATES:
                self.showCharacter_(None)
            self.refresh_menu()

    def tick_(self, timer):
        if self.is_hidden:
            return  # 안 보이는 창은 굳이 프레임을 갈아끼우지 않음
        now = timer.fireDate().timeIntervalSinceReferenceDate()
        if now < self.next_advance_at:
            return
        images, duration = self.frames_cache[self.current_state]
        self.frame_idx = (self.frame_idx + 1) % len(images)
        self.image_view.setImage_(images[self.frame_idx])
        self.next_advance_at = now + duration

    def pollState_(self, timer):
        now = timer.fireDate().timeIntervalSinceReferenceDate()
        if self.last_activity_at is None:
            self.last_activity_at = now
        try:
            mtime = os.path.getmtime(STATE_FILE)
        except OSError:
            mtime = None

        if mtime != self.last_mtime:
            self.last_mtime = mtime
            self.last_activity_at = now
            try:
                with open(STATE_FILE) as f:
                    new_state = f.read().strip()
            except OSError:
                new_state = "idle"
            self.set_state(new_state)
            self.state_changed_at = now

        # 일정 시간 동안 아무 이벤트도 없으면 자는 모습으로 전환
        if (
            self.current_state != "sleeping"
            and (now - self.last_activity_at) > SLEEP_TIMEOUT_SECONDS
        ):
            self.set_state("sleeping", force=True)
            self.state_changed_at = now

        revert_after = AUTO_REVERT_SECONDS.get(self.current_state)
        if revert_after is not None:
            if (now - self.state_changed_at) > revert_after:
                self.set_state("idle")
                self.state_changed_at = now


_controller = None  # GC 방지를 위해 전역에서 강한 참조 유지


def main():
    global _controller
    os.makedirs(STATE_DIR, exist_ok=True)
    if not os.path.exists(STATE_FILE):
        with open(STATE_FILE, "w") as f:
            f.write("idle")

    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    _controller = AppController.alloc().init()
    app.run()


if __name__ == "__main__":
    main()
