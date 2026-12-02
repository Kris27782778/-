import ChatWindow from "@/components/chat/ChatWindow";
import { BySystem, Notice, RequireRole } from "@/components/system/Guards";

export default function ChatPage() {
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <BySystem
        system1={<ChatWindow />}
        system2={
          <RequireRole role="customer">
            {/* System 2 的聊天走 SSE（POST /api/chat/stream，工作包 D），完成後在這裡接上 */}
            <Notice title="System 2 聊天功能開發中">
              多代理聊天（Coordinator、專責 Agent、Audit Agent）完成後會在這裡啟用。
            </Notice>
          </RequireRole>
        }
      />
    </div>
  );
}
