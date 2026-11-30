import {loadFont} from "@remotion/fonts";
import {staticFile} from "remotion";

void loadFont({
  family: "EB Garamond",
  url: staticFile("fonts/eb-garamond-latin-600.woff2"),
  weight: "600",
});

void loadFont({
  family: "Plus Jakarta Sans",
  url: staticFile("fonts/plus-jakarta-sans-latin-400.woff2"),
  weight: "400",
});

void loadFont({
  family: "Plus Jakarta Sans",
  url: staticFile("fonts/plus-jakarta-sans-latin-700.woff2"),
  weight: "700",
});
