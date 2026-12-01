# Agent Dashboard — VSCode extension

Nhúng web dashboard "Agent Dashboard" vào VSCode (giống Agent Standup): một panel
webview bên trong VSC, tự khởi động server Python và hiển thị bảng nhân viên —
tạo agent, theo dõi, giao việc, duyệt permission... ngay trong editor.

Extension chỉ là **vỏ**: nó spawn `python -m agent_dashboard` rồi nhúng trang web
qua iframe. Toàn bộ logic agent nằm ở server Python (chạy bằng gói Claude
subscription, không cần API key).

## Yêu cầu
- Đã cài package ở repo cha: `cd .. && pip install -e .`
- Đã đăng nhập claude subscription một lần (xem README chính của repo).
- Python trên PATH (hoặc chỉ đường dẫn qua cấu hình `agentDashboard.python`).

## Chạy thử (Extension Development Host)
1. Mở thư mục `vscode-extension/` này trong VSCode.
2. Nhấn **F5** → một cửa sổ VSCode mới (Extension Development Host) mở ra.
3. `Ctrl+Shift+P` → **"Agent Dashboard: Mở bảng điều khiển"**.
4. Panel webview mở, server tự khởi động, bảng nhân viên hiện ra.

## Đóng gói thành .vsix (cài vĩnh viễn)
```bash
npm i -g @vscode/vsce
cd vscode-extension
vsce package        # tạo agent-dashboard-0.1.0.vsix
```
Cài: `code --install-extension agent-dashboard-0.1.0.vsix`, hoặc trong VSC:
Extensions → ⋯ → *Install from VSIX*.

## Lệnh
| Lệnh | Việc |
|---|---|
| `Agent Dashboard: Mở bảng điều khiển` | Khởi động server (nếu chưa chạy) + mở webview |
| `Agent Dashboard: Dừng server` | Tắt server + đóng panel |

## Cấu hình (Settings → Agent Dashboard)
| Khóa | Mặc định | Ý nghĩa |
|---|---|---|
| `agentDashboard.python` | `python` | Lệnh Python chạy server |
| `agentDashboard.cwd` | *(workspace)* | Thư mục agent làm việc & lưu `state.json` |
| `agentDashboard.port` | `8787` | Cổng server local |

## Ghi chú
- Đóng panel **không** tắt server — agent vẫn chạy ngầm (backend là nguồn sự thật),
  mở lại là nối tiếp. Muốn tắt hẳn dùng lệnh *Dừng server*.
- Nếu server đang chạy sẵn (vd bạn mở bằng terminal), extension **dùng lại** cổng đó.
- ⚠️ Vẫn giữ ranh giới data: chỉ dùng cho dự án **không nhạy cảm / công khai**.
