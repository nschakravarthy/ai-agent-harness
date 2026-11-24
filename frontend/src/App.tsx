import { useAuth } from "./context/AuthContext";
import AuthPage from "./pages/AuthPage";
import ChatPage from "./pages/ChatPage";

export default function App() {
  const { session } = useAuth();
  // Keyed by user so switching accounts remounts the chat state from scratch.
  return session ? <ChatPage key={session.userId} /> : <AuthPage />;
}
