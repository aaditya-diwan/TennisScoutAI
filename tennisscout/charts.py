"""Chart generation. All charts are written into an output directory and the
tool result carries the saved path so the UI can render them."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # headless: works in Streamlit workers and CI

import matplotlib.patches as mpatches
import matplotlib.pyplot as plt

WIN_COLOR = "#2ecc71"
LOSS_COLOR = "#e74c3c"
P1_COLOR = "#3498db"
P2_COLOR = "#e67e22"


class ChartGenerator:
    def __init__(self, output_dir: Path):
        self.output_dir = output_dir
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def _save(self, fig, filename: str) -> str:
        path = self.output_dir / filename
        fig.savefig(path, dpi=150, bbox_inches="tight")
        plt.close(fig)
        return str(path)

    def generate_form_chart(self, player1_name: str, player1_results: list,
                            player2_name: str, player2_results: list) -> dict:
        fig, axes = plt.subplots(1, 2, figsize=(14, 5))
        fig.suptitle("Recent Match Form (last 10 matches)", fontsize=14, fontweight="bold", y=1.02)

        for ax, name, results in ((axes[0], player1_name, player1_results),
                                  (axes[1], player2_name, player2_results)):
            recent = results[-10:]
            colours = [WIN_COLOR if r == "W" else LOSS_COLOR for r in recent]
            x_pos = list(range(len(recent)))
            bars = ax.bar(x_pos, [1] * len(recent), color=colours,
                          edgecolor="white", linewidth=0.5, width=0.8)
            for bar, result in zip(bars, recent):
                ax.text(bar.get_x() + bar.get_width() / 2, 0.5, result,
                        ha="center", va="center", fontsize=12, fontweight="bold", color="white")
            ax.set_title(f"{name}\n({recent.count('W')}W – {recent.count('L')}L in last {len(recent)})",
                         fontsize=11, fontweight="bold")
            ax.set_yticks([])
            ax.set_xticks(x_pos)
            ax.set_xticklabels([f"M{i + 1}" for i in x_pos], fontsize=8)
            ax.set_xlabel("Matches (oldest → newest)", fontsize=9)
            for spine in ("top", "right", "left"):
                ax.spines[spine].set_visible(False)
            ax.set_ylim(0, 1.3)

        fig.legend(handles=[mpatches.Patch(color=WIN_COLOR, label="Win"),
                            mpatches.Patch(color=LOSS_COLOR, label="Loss")],
                   loc="lower center", ncol=2, fontsize=10, bbox_to_anchor=(0.5, -0.08))
        fig.tight_layout()
        path = self._save(fig, "form_chart.png")
        return {"status": "saved", "file": path}

    def generate_h2h_chart(self, player1_name: str, player1_wins: int,
                           player2_name: str, player2_wins: int) -> dict:
        total = player1_wins + player2_wins
        if total == 0:
            return {"status": "skipped", "reason": "No H2H data available"}

        p1_pct, p2_pct = player1_wins / total, player2_wins / total
        fig, ax = plt.subplots(figsize=(10, 3))
        ax.barh(0, p1_pct, color=P1_COLOR, height=0.5, label=player1_name)
        ax.barh(0, p2_pct, left=p1_pct, color=P2_COLOR, height=0.5, label=player2_name)
        if p1_pct > 0.12:
            ax.text(p1_pct / 2, 0, f"{player1_wins}W\n({p1_pct * 100:.0f}%)",
                    ha="center", va="center", fontsize=11, fontweight="bold", color="white")
        if p2_pct > 0.12:
            ax.text(p1_pct + p2_pct / 2, 0, f"{player2_wins}W\n({p2_pct * 100:.0f}%)",
                    ha="center", va="center", fontsize=11, fontweight="bold", color="white")
        ax.set_xlim(0, 1)
        ax.set_ylim(-0.5, 0.5)
        ax.set_yticks([])
        ax.set_xticks([])
        ax.set_title(f"Head-to-Head Record — {total} total meetings",
                     fontsize=12, fontweight="bold", pad=12)
        ax.legend(loc="lower center", bbox_to_anchor=(0.5, -0.55), ncol=2, fontsize=10)
        for spine in ax.spines.values():
            spine.set_visible(False)
        fig.tight_layout()
        path = self._save(fig, "h2h_chart.png")
        return {"status": "saved", "file": path}

    def generate_surface_chart(self, player1_name: str, player1_matches: list,
                               player2_name: str, player2_matches: list) -> dict:
        surfaces = ["Hard", "Clay", "Grass"]

        def winrate(matches, surface):
            relevant = [m for m in matches if str(m.get("surface", "")).capitalize().startswith(surface)]
            wins = sum(1 for m in relevant if m.get("result") == "W")
            return wins, len(relevant)

        p1_rates, p2_rates, p1_labels, p2_labels = [], [], [], []
        for surf in surfaces:
            w1, n1 = winrate(player1_matches, surf)
            w2, n2 = winrate(player2_matches, surf)
            p1_rates.append(round(w1 / n1 * 100, 1) if n1 else 0)
            p2_rates.append(round(w2 / n2 * 100, 1) if n2 else 0)
            p1_labels.append(f"{w1}/{n1}")
            p2_labels.append(f"{w2}/{n2}")

        x, width = [0, 1, 2], 0.35
        fig, ax = plt.subplots(figsize=(10, 6))
        bars1 = ax.bar([i - width / 2 for i in x], p1_rates, width, label=player1_name,
                       color=P1_COLOR, alpha=0.85)
        bars2 = ax.bar([i + width / 2 for i in x], p2_rates, width, label=player2_name,
                       color=P2_COLOR, alpha=0.85)
        for bar, label in zip(bars1, p1_labels):
            ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 1,
                    label, ha="center", va="bottom", fontsize=9, color=P1_COLOR)
        for bar, label in zip(bars2, p2_labels):
            ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 1,
                    label, ha="center", va="bottom", fontsize=9, color=P2_COLOR)
        ax.set_xticks(x)
        ax.set_xticklabels(surfaces, fontsize=11)
        ax.set_ylabel("Win Rate (%)", fontsize=10)
        ax.set_ylim(0, 115)
        ax.set_title("Win Rate by Surface — last 6 months\n(labels = wins/matches played)",
                     fontsize=11, fontweight="bold")
        ax.legend(fontsize=10)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.axhline(y=50, color="gray", linestyle="--", alpha=0.4, linewidth=0.8)
        fig.tight_layout()
        path = self._save(fig, "surface_chart.png")
        return {"status": "saved", "file": path}

    def generate_weather_chart(self, city: str, temperature_c: float, wind_speed_kmh: float,
                               humidity_pct: int, weather_description: str) -> dict:
        fig, axes = plt.subplots(1, 3, figsize=(13, 4))
        fig.suptitle(f"Match Venue Weather — {city}\n({weather_description})",
                     fontsize=13, fontweight="bold")

        panels = [
            ("Temperature", f"{temperature_c}°C",
             min(max((temperature_c - 5) / 45, 0), 1),
             self._temp_style(temperature_c)),
            ("Wind Speed", f"{wind_speed_kmh} km/h",
             min(wind_speed_kmh / 60, 1),
             self._wind_style(wind_speed_kmh)),
            ("Humidity", f"{humidity_pct}%",
             humidity_pct / 100,
             self._humidity_style(humidity_pct)),
        ]
        for ax, (title, value, norm, (color, label)) in zip(axes, panels):
            ax.barh(0, norm, color=color, height=0.4)
            ax.barh(0, 1 - norm, left=norm, color="#ecf0f1", height=0.4)
            ax.text(0.5, 0.6, value, ha="center", va="center",
                    fontsize=20, fontweight="bold", transform=ax.transAxes)
            ax.text(0.5, 0.2, label, ha="center", va="center",
                    fontsize=10, color=color, transform=ax.transAxes)
            ax.set_xlim(0, 1)
            ax.set_ylim(-0.5, 1.0)
            ax.axis("off")
            ax.set_title(title, fontsize=11)

        fig.tight_layout()
        path = self._save(fig, "weather_chart.png")
        return {"status": "saved", "file": path}

    @staticmethod
    def _temp_style(temp_c: float) -> tuple[str, str]:
        if temp_c >= 35:
            return "#e74c3c", "Extreme heat"
        if temp_c >= 28:
            return "#e67e22", "Hot"
        if temp_c >= 18:
            return "#2ecc71", "Comfortable"
        return "#3498db", "Cool"

    @staticmethod
    def _wind_style(wind_kmh: float) -> tuple[str, str]:
        if wind_kmh >= 30:
            return "#e74c3c", "Disruptive"
        if wind_kmh >= 20:
            return "#e67e22", "Breezy"
        if wind_kmh >= 10:
            return "#f1c40f", "Light"
        return "#2ecc71", "Calm"

    @staticmethod
    def _humidity_style(humidity: int) -> tuple[str, str]:
        if humidity >= 80:
            return "#9b59b6", "Very humid"
        if humidity >= 60:
            return "#3498db", "Humid"
        return "#2ecc71", "Comfortable"
