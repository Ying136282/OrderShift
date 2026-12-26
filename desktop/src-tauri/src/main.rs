// OrderShift 桌面壳主入口：调用库 run()（骨架同 Tauri v2 标准两件式）
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    ordershift_lib::run()
}
