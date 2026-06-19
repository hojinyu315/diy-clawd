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
)
from Foundation import NSObject, NSTimer

STATE_DIR = os.path.expanduser("~/diy-clawd")
STATE_FILE = os.path.join(STATE_DIR, "state.txt")
ASSETS_DIR = os.path.join(STATE_DIR, "assets_frames")

STATES = ["idle", "thinking", "working", "done", "notify", "sleeping"]
AUTO_REVERT_SECONDS = {"done": 5}
SLEEP_TIMEOUT_SECONDS = 180
POLL_SECONDS = 0.3
ANIM_TICK_SECONDS = 0.02
CHAR_W = 90
CHAR_H = 180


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


class AppController(NSObject):
    def init(self):
        self = objc.super(AppController, self).init()
        if self is None:
            return None

        self.frames_cache = {s: load_frames(s) for s in STATES}
        self.current_state = "idle"
        self.frame_idx = 0
        self.last_mtime = None
        self.last_activity_at = None
        self.state_changed_at = 0.0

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

        self.image_view = DraggableImageView.alloc().initWithFrame_(
            NSMakeRect(0, 0, CHAR_W, CHAR_H)
        )
        # 이미지가 이미 최종 표시 크기로 만들어져 있어서, 런타임에 추가로 리사이즈하지 않음
        # (리사이즈 시 premultiplied alpha 처리가 안 되어 가장자리에 색 번짐이 생기는 문제 방지)
        self.image_view.setImageScaling_(NSImageScaleNone)

        self.window.setContentView_(self.image_view)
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

    def set_state(self, state, force=False):
        if state not in self.frames_cache:
            return
        if state != self.current_state or force:
            self.current_state = state
            self.frame_idx = 0
            images, _ = self.frames_cache[self.current_state]
            self.image_view.setImage_(images[0])
            self.next_advance_at = 0.0

    def tick_(self, timer):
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
