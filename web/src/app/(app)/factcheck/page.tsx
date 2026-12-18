import type { Metadata } from "next";
import { FactCheckClient } from "@/components/FactCheckClient";

export const metadata: Metadata = { title: "Fact-check" };

export default function FactCheckPage() {
  return <FactCheckClient />;
}
