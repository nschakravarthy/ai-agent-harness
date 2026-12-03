import { useState } from "react";
import ChatWindow from "../components/ChatWindow";
import Sidebar from "../components/Sidebar";
import { useAuth } from "../context/AuthContext";
import { useChats } from "../hooks/useChats";

export default function ChatPage() {
  const { session, logout } = useAuth();
  const chats = useChats(session!.userId);
  const [sidebarOpen, setSidebarOpen] = useState(false);

  const close = () => setSidebarOpen(false);

  return (
    <div className={`chat-layout ${sidebarOpen ? "sidebar-open" : ""}`}>
      <Sidebar
        email={session!.email}
        threads={chats.threads}
        activeId={chats.activeId}
        onNewChat={() => {
          chats.newChat();
          close();
        }}
        onSelect={(id) => {
          chats.select(id);
          close();
        }}
        onLogout={logout}
        folders={chats.folders}
        onCreateFolder={chats.createFolder}
        onRenameFolder={chats.renameFolder}
        onDeleteFolder={chats.deleteFolder}
        onMoveThread={chats.moveThread}
        onDeleteThread={chats.deleteThread}
      />
      <div className="scrim" onClick={close} aria-hidden />
      <ChatWindow
        thread={chats.active}
        pending={chats.isPending}
        loading={chats.isLoading}
        notice={chats.loadError}
        email={session!.email}
        onSend={chats.send}
        onRetry={chats.retry}
        onNewChat={chats.newChat}
        onOpenSidebar={() => setSidebarOpen(true)}
      />
    </div>
  );
}
