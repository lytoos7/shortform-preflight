// DEMO FILE: Intentionally contains 9:16 safe-zone collisions (px, %, rem, Tailwind)
// plus safe controls (bottom: 40rem = 640px) to demonstrate unit-aware linting.
import React from "react";

export const ShortVideoOverlay: React.FC = () => {
  return (
    <div style={{ width: 1080, height: 1920, position: "relative", background: "#0f172a" }}>
      {/* RISK (HIGH): top: 8% (~154px) collides with TikTok/Reels/Shorts top navigation */}
      <header style={{ position: "absolute", top: "8%", left: 80 }}>
        <h1>EPISODE 01 — SEJARAH DUNIA</h1>
      </header>

      {/* SAFE CONTROL: bottom: 40rem (640px) clears the 538px bottom HUD zone cleanly */}
      <section style={{ position: "absolute", bottom: "40rem", left: 80 }}>
        <p>Teks di zona aman (640px dari bawah)</p>
      </section>

      {/* RISK (HIGH): Tailwind right-6 (24px) collides with Like/Comment/Share vertical rail */}
      <aside className="absolute top-[960px] right-6">
        <span>SWIPE UP</span>
      </aside>

      {/* RISK (CRITICAL): bottom: 180px is buried behind Reels/TikTok caption & audio bar */}
      <div style={{ position: "absolute", bottom: 180, left: 60 }}>
        <p>Follow sekarang untuk lanjut ke bagian kedua!</p>
      </div>
    </div>
  );
};
