import type { Metadata } from "next";
import { StudioClient } from "@/components/studio/StudioClient";

export const metadata: Metadata = { title: "News Studio" };

export default function StudioPage() {
  return <StudioClient />;
}
