// OrderShift 桌面壳库入口：仅装载 src/ui 静态界面（frontendDist 单源指向），零写口零数据集成（后端集成属步5）
#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
