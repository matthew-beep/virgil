"use client";

import { useRouter } from "next/navigation";

import { useModel } from "@/hooks/useModel";

import { useAppearance } from "./Appearance";
import { useStepAway } from "./StepAway";
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from "../ui/Menu";
import Pill from "../ui/Pill";

const GEAR = "M12 3l7.8 4.5v9L12 21l-7.8-4.5v-9zM12 9.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z";
const MOON = "M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z";
const SUN =
  "M12 4V2M12 22v-2M4 12H2M22 12h-2M5.6 5.6L4.2 4.2M19.8 19.8l-1.4-1.4M5.6 18.4l-1.4 1.4M19.8 4.2l-1.4 1.4M12 7a5 5 0 110 10 5 5 0 010-10z";

// The account chip at the foot of the sidebar and the menu it opens. The green dot is
// live: on once the backend reports a model name, proof llama-server is up.
export default function AccountCard() {
  const router = useRouter();
  const model = useModel().data?.name ?? undefined;
  const { theme, setThemeChoice } = useAppearance();
  const { stepAway } = useStepAway();

  return (
    <Menu>
      <MenuTrigger className="account-chip">
        <span className="account-avatar" aria-hidden="true">
          H<span className={model ? "account-dot done" : "account-dot"} />
        </span>
        <span className="account-text">
          <span className="account-name">homelab</span>
          <span className="account-sub">{model ? "Model ready" : "No model loaded"}</span>
        </span>
        <svg className="account-chev" width="13" height="13" viewBox="0 0 24 24" aria-hidden="true">
          <path d="M6 9l6 6 6-6" />
        </svg>
      </MenuTrigger>

      <MenuContent side="top" align="start" sideOffset={8} className="account-menu">
        <div className="account-head">
          <span className="account-avatar" aria-hidden="true">
            H
          </span>
          <span className="account-text">
            <span className="account-name">homelab</span>
            <span className="account-sub" title={model}>
              {model ?? "No model loaded"}
            </span>
          </span>
          {model ? (
            <Pill size="sm" tone="done">
              Ready
            </Pill>
          ) : (
            <Pill size="sm">Offline</Pill>
          )}
        </div>
        <MenuSeparator />
        <MenuItem onClick={() => router.push("/settings")}>
          <Icon path={GEAR} />
          Settings
        </MenuItem>
        <MenuItem onClick={() => setThemeChoice(theme === "dark" ? "light" : "dark")}>
          <Icon path={theme === "dark" ? SUN : MOON} />
          {theme === "dark" ? "Light theme" : "Dark theme"}
        </MenuItem>
        <MenuItem onClick={stepAway}>
          <Icon path={MOON} />
          Step away
        </MenuItem>
      </MenuContent>
    </Menu>
  );
}

function Icon({ path }: { path: string }) {
  return (
    <svg className="sb-icon" width="15" height="15" viewBox="0 0 24 24" aria-hidden="true">
      <path d={path} />
    </svg>
  );
}
