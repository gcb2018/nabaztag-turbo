"use client";

import { Megaphone, Settings, History, Coins, ScrollText, Smile, AudioLines, ShieldCheck, BookOpen, Rabbit, Lock } from "lucide-react";
import { NavShell, type NavItem } from "./nav-shell";

const navItems: NavItem[] = [
  {
    href: "/settings",
    label: "Settings",
    icon: Settings,
    children: [
      { href: "/settings/personality", label: "Personality", icon: Smile },
      { href: "/settings/voice", label: "Voice & model", icon: AudioLines },
      { href: "/settings/rules", label: "Rules", icon: ShieldCheck },
      { href: "/settings/knowledge", label: "Knowledge & memory", icon: BookOpen },
      { href: "/settings/rabbit", label: "The rabbit", icon: Rabbit },
      { href: "/settings/privacy", label: "Privacy & limits", icon: Lock },
    ],
  },
  { href: "/message", label: "Send message", icon: Megaphone },
  { href: "/history", label: "History", icon: History },
  { href: "/usage", label: "Usage", icon: Coins },
  { href: "/logs", label: "Logs", icon: ScrollText },
];

export function Nav() {
  return <NavShell title="Nabaztag Turbo" navItems={navItems} />;
}
