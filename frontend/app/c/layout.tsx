import ChatView from "../ChatView";
import Sidebar from "../Sidebar";

// Every /c/... URL shares this layout, and Next keeps a layout mounted while
// navigating between its pages. ChatView lives here rather than in the page so
// the URL can change from /c/new to /c/{id} while the first reply is still
// streaming without remounting it. The pages themselves render nothing.
export default function ChatLayout({ children }: { children: React.ReactNode }) {
  return (
    <main>
      <Sidebar />
      <ChatView />
      {children}
    </main>
  );
}
