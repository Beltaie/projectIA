"use client";

import ProgramCatalog from "@/components/ProgramCatalog";
import ChatBox from "@/components/ChatBox";
import SiteHeader from "@/components/SiteHeader";

export default function Home() {
  return (
    <div className="min-h-screen bg-[#F8FAFC] text-slate-900">
      <SiteHeader />

      <main className="mx-auto grid max-w-7xl gap-8 px-6 py-8 lg:grid-cols-12">
        <div className="lg:col-span-7">
          <ProgramCatalog />
        </div>
        <div className="lg:col-span-5">
          <ChatBox />
        </div>
      </main>
    </div>
  );
}