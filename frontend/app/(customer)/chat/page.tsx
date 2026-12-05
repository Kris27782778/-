import ChatWindow from "@/components/chat/ChatWindow";
import Chat2Window from "@/components/system2/chat/Chat2Window";
import { BySystem, RequireRole } from "@/components/system/Guards";

export default function ChatPage() {
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <BySystem
        system1={<ChatWindow />}
        system2={
          <RequireRole role="customer">
            <Chat2Window />
          </RequireRole>
        }
      />
    </div>
  );
}
