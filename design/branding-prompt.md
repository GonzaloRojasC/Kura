# Branding prompt for Gemini

A prompt for Gemini (Nano Banana Pro image model) to propose Kura's brand:
logo, color palette and fonts. Written following Higgsfield's prompting guide:
one clear subject, an explicit composition and aspect ratio, literal text in
double quotes with the font family named, color anchors with proportions,
and a few explicit exclusions.

Attach the two references with the prompt:
`design/references/moodboard/background-blue-dot-glow.png` (background mood)
and `design/references/colors-and-type/logo-style-21st.png` (logo style).

## Prompt

```text
Create a brand identity board for "Kura", a personal, self-hosted link library app. You save links from YouTube, TikTok, Instagram and articles; Kura summarizes and tags them and keeps them in Spaces on your own PC and phone. The name comes from the Japanese "kura" (蔵), a storehouse where valuables are kept, and from "curate". The feeling: calm, precise, private, a quiet vault for what you want to remember.

Style: minimal and modern product design in the spirit of Linear and Framer. Dark interface first. Fluid, soft, nothing loud.

Composition: one landscape board, aspect ratio 16:9, flat presentation on a near-black background, clean grid with generous spacing. Four areas:

1. Logo, top left, the largest area: a simple geometric mark followed by the wordmark "KURA" in a bold geometric sans-serif (like Inter Display or Geist, weight 700), white on black, in the style of the attached logo reference: a compact monochrome symbol built from a few solid shapes, sitting left of the wordmark at the same height. The mark should suggest a storehouse or a stack of saved cards (for example, rounded blocks forming a "K" or a container), readable at 16 px. Show it also as a square app icon with rounded corners, the mark alone on a dark blue gradient.

2. Color palette, top right: six large swatches with their HEX codes written below each in a monospaced font. Color anchors: near-black background (#07090D range), deep navy surface, electric blue accent, soft celeste (light sky blue) glow, cool gray text, white. Proportions as used in the app: 70% near-black and navy, 20% grays and white text, 10% blue and celeste accents.

3. Typography, bottom left: a type specimen with three lines. The heading "Tu biblioteca, a tu manera" in the same geometric sans-serif, weight 700. The body text "Guardá, resumí y encontrá lo que importa." in the same family, weight 400. A label "space · inbox · 16:9" in a monospaced font (like Geist Mono or JetBrains Mono). Write the font names in small text next to each line.

4. Mood, bottom right: a dark background made of a fine grid of small dots, with soft blurred glows of blue and celeste light behind it, as in the attached background reference, and a few rounded cards on top arranged as a bento grid: one wide 16:9 video card, one tall 9:16 vertical video card and one text-led article card, with subtle borders and a faint glass effect.

Rendering: crisp vector-like edges, flat colors on the logo, sharp legible text exactly as written in quotes, accurate HEX codes, consistent spacing.

Avoid: gradients or effects on the wordmark itself, extra words or invented text, mascots, 3D chrome, neon overload, busy patterns behind the logo, any existing company's logo.
```

## After the first result

Change one thing per round, as the guide suggests. For example:

- "Keep everything, but make the mark simpler: two shapes only."
- "Keep the board, but try a warmer accent instead of electric blue."
- "Show three alternative marks side by side, same wordmark and palette."
