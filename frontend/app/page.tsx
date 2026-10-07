import { redirect } from "next/navigation";

// `/` becomes the dashboard later; for now it opens a blank chat.
export default function Home() {
  redirect("/c/new");
}
