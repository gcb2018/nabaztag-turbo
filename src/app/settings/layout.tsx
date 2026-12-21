import { SettingsForm } from "./form";

export default function SettingsLayout({ children }: { children: React.ReactNode }) {
  return <SettingsForm>{children}</SettingsForm>;
}
