"use client";

import Image from "next/image";
import type { ReactNode } from "react";

import { DEFAULT_ART_OPACITY, DEFAULT_CARD_FILL, DEFAULT_SIDEBAR_FILL, useAppearance } from "../Appearance";
import { BACKGROUNDS } from "../backgrounds";
import Rise from "../Rise";
import { useStepAway } from "../StepAway";
import type { ThemeChoice } from "../themes";

const THEMES: { value: ThemeChoice; label: string }[] = [
  { value: "dark", label: "Dark" },
  { value: "light", label: "Light" },
  { value: "system", label: "System" },
];

const OPACITY_PRESETS = [
  { label: "Off", value: 0 },
  { label: "Faint", value: 25 },
  { label: "Soft", value: 50 },
  { label: "Full", value: 100 },
];

function fillPresets(fallback: number) {
  return [
    { label: "Clear", value: 40 },
    { label: "Default", value: fallback },
    { label: "Solid", value: 100 },
  ];
}

export default function SettingsView() {
  const a = useAppearance();
  const { stepAway } = useStepAway();
  // The default differs by theme, so it takes its place among the others.
  const opacityPresets = [...OPACITY_PRESETS, { label: "Default", value: DEFAULT_ART_OPACITY[a.theme] }].sort(
    (x, y) => x.value - y.value,
  );

  return (
    <div className="stage scrolls">
      <Rise className="screen-head">
        <div className="screen-head-text">
          <span className="meta">homelab · this device</span>
          <h1 className="screen-title">Settings</h1>
        </div>
      </Rise>

      <section className="section settings-section" aria-labelledby="appearance">
        <div className="section-head">
          <h2 className="section-title" id="appearance">
            Appearance
          </h2>
          <span className="status-line">
            {a.theme} · {a.art?.name ?? "No background"}
          </span>
        </div>
        <Rise className="card settings-card">
          <Row title="Theme" description="Dark is warm near-black; light is the paper version.">
            <div className="seg" role="group" aria-label="Theme">
              <span
                className="seg-pill"
                aria-hidden="true"
                style={{ transform: `translateX(${THEMES.findIndex((t) => t.value === a.themeChoice) * 100}%)` }}
              />
              {THEMES.map((t) => (
                <button
                  key={t.value}
                  type="button"
                  className="seg-option"
                  aria-pressed={a.themeChoice === t.value}
                  onClick={() => a.setThemeChoice(t.value)}
                >
                  {t.label}
                </button>
              ))}
            </div>
          </Row>

          <div className="settings-row stacked">
            <RowText title="Background" description="What sits behind your pages." />
            <div className="bg-grid">
              {BACKGROUNDS.map((art) => (
                <BackgroundOption
                  key={art.id}
                  label={art.name}
                  sub={`Video · ${art.megabytes < 1 ? "<1" : Math.round(art.megabytes)} MB`}
                  on={a.art?.id === art.id}
                  onPick={() => a.setBackground(art.id)}
                >
                  <Image src={art.poster} alt="" fill sizes="200px" />
                </BackgroundOption>
              ))}
              <BackgroundOption label="None" sub="Plain ground" on={a.ready && !a.art} onPick={() => a.setBackground("none")} />
            </div>
          </div>
        </Rise>
      </section>

      <section className="section settings-section" aria-labelledby="background-art">
        <div className="section-head">
          <h2 className="section-title" id="background-art">
            Background art
          </h2>
          <span className="status-line">Changes apply now</span>
        </div>
        <Rise className="card settings-card">
          <Slider
            id="art-opacity"
            title="Opacity"
            description={`How strongly the background shows behind your pages. Remembered separately for the ${a.theme} theme.`}
            value={a.artOpacity}
            onChange={a.setArtOpacity}
            presets={opacityPresets}
          />
          <Slider
            id="sidebar-fill"
            title="Sidebar fill"
            description="How solid the sidebar is. Lower lets more of the background through."
            value={a.sidebarFill}
            onChange={a.setSidebarFill}
            presets={fillPresets(DEFAULT_SIDEBAR_FILL[a.theme])}
          />
          <Slider
            id="card-fill"
            title="Card fill"
            description="How solid cards are, including the chat. Lower can make text harder to read."
            value={a.cardFill}
            onChange={a.setCardFill}
            presets={fillPresets(DEFAULT_CARD_FILL)}
          />
          <Row title="Background moves" description="Off keeps a still picture, and is easier on the GPU.">
            <button
              type="button"
              role="switch"
              aria-checked={a.moving}
              aria-label="Background moves"
              className="switch"
              onClick={() => a.setMoving(!a.moving)}
            >
              <span />
            </button>
          </Row>
          <Row title="Step away" description="Clears the screen down to the background and a short summary.">
            <button type="button" className="btn" onClick={stepAway}>
              Step away now
            </button>
          </Row>
        </Rise>
      </section>
    </div>
  );
}

function RowText({ title, description }: { title: string; description: string }) {
  return (
    <span className="settings-text">
      <span className="settings-title">{title}</span>
      <span className="settings-description">{description}</span>
    </span>
  );
}

function Row({ title, description, children }: { title: string; description: string; children: ReactNode }) {
  return (
    <div className="settings-row">
      <RowText title={title} description={description} />
      {children}
    </div>
  );
}

function BackgroundOption({
  label,
  sub,
  on,
  onPick,
  children,
}: {
  label: string;
  sub: string;
  on: boolean;
  onPick: () => void;
  children?: ReactNode;
}) {
  return (
    <button type="button" className="bg-option" aria-pressed={on} onClick={onPick}>
      <span className="bg-thumb">{children}</span>
      <span className="settings-title small">{label}</span>
      <span className="bg-sub">{sub}</span>
    </button>
  );
}

function Slider({
  id,
  title,
  description,
  value,
  onChange,
  presets,
}: {
  id: string;
  title: string;
  description: string;
  value: number;
  onChange: (value: number) => void;
  presets: { label: string; value: number }[];
}) {
  return (
    <div className="settings-row stacked">
      <div className="slider-head">
        <label htmlFor={id} className="settings-text">
          <span className="settings-title">{title}</span>
          <span className="settings-description">{description}</span>
        </label>
        <span className="slider-value">{value}%</span>
      </div>
      <input
        id={id}
        className="slider"
        type="range"
        min={0}
        max={100}
        step={1}
        value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        style={{ background: `linear-gradient(90deg, var(--ink) ${value}%, var(--track) ${value}%)` }}
      />
      <div className="presets">
        {presets.map((p) => (
          <button key={p.label} type="button" className="preset" aria-pressed={value === p.value} onClick={() => onChange(p.value)}>
            {p.label}
          </button>
        ))}
      </div>
    </div>
  );
}
