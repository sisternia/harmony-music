const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const root = path.resolve(__dirname, "..");
const read = (rel) => fs.readFileSync(path.join(root, rel), "utf8");

test("i18n module locks UI cleanly to Vietnamese and clears stale EN/JA storage", () => {
  const src = read("src/i18n/index.ts");
  assert.match(src, /export type Lang = "vi";/);
  assert.doesNotMatch(src, /const ja\s*=/);
  assert.doesNotMatch(src, /const en\s*[:=]/);
  assert.match(src, /localStorage\.setItem\("cover-studio:lang", LOCKED_LANG\)/);
  assert.equal(/[\u3040-\u30ff\u4e00-\u9faf]/.test(src), false, "i18n/index.ts must not contain Japanese text");
});

test("Navbar and RootLayout use consistent Vietnamese labels without broken EN branches", () => {
  const navbar = read("src/components/layout/Navbar.tsx");
  const layout = read("src/app/_layout.tsx");

  assert.doesNotMatch(navbar, /New transcription/);
  assert.doesNotMatch(navbar, /RECENT PROJECTS/);
  assert.doesNotMatch(navbar, /Research Demo/);
  assert.doesNotMatch(navbar, /useLang/);
  assert.match(navbar, /Tạo bản nhạc mới/);
  assert.match(navbar, /DỰ ÁN GẦN ĐÂY/);

  assert.doesNotMatch(layout, /"New transcription"/);
  assert.doesNotMatch(layout, /"Projects"/);
  assert.doesNotMatch(layout, /"Login"/);
  assert.match(layout, /"Tạo bản nhạc mới"/);
  assert.match(layout, /"Dự án"/);
});

test("Profile settings does not expose half-translated EN/JA UI language toggles", () => {
  const profile = read("src/features/user/profile/screen/ProfilePage.tsx");
  assert.doesNotMatch(profile, /\bLANG_OPTIONS\b/);
  assert.doesNotMatch(profile, /Switched to English/);
  assert.doesNotMatch(profile, /日本語に切り替えました/);
  assert.match(profile, /Tiếng Việt \(Chuẩn\)/);
  // Keep Songscription multi-language lyrics recognition options intact!
  assert.match(profile, /\bLYRICS_LANG_OPTIONS\b/);
});

test("Route architecture mounts Landing Page at / and Studio at /studio with clean redirects", () => {
  const rootIndex = read("src/app/index.tsx");
  const studioRoute = read("src/app/(routes)/studio.tsx");
  const legacyLanding = read("src/app/(routes)/landing.tsx");
  const legacyNew = read("src/app/(routes)/new.tsx");
  const layout = read("src/app/_layout.tsx");
  const navbar = read("src/components/layout/Navbar.tsx");
  const landing = read("src/features/landing/screen/LandingPage.tsx");
  const cssTypes = read("src/types/css.d.ts");

  assert.match(rootIndex, /LandingDOM/);
  assert.match(studioRoute, /StudioRouteScreen/);
  assert.match(legacyLanding, /Redirect href=\{"\/"/);
  assert.match(legacyNew, /Redirect href=\{"\/studio"/);
  const studioRouteBlock = layout.match(/function isStudioWebRoute[\s\S]*?\n\}/)?.[0] ?? "";
  assert.ok(studioRouteBlock.length > 0, "isStudioWebRoute helper must exist in _layout.tsx");
  assert.doesNotMatch(studioRouteBlock, /path === "\/"/);
  assert.match(studioRouteBlock, /path === "\/studio"/);
  assert.match(navbar, /navigate\("\/studio"\)/);
  assert.match(navbar, /navigate\("\/"\)/);
  assert.doesNotMatch(navbar, /navigate\("\/landing"\)/);
  assert.doesNotMatch(landing, /go\("\/"\)/);
  assert.match(landing, /go\("\/studio"\)/);
  assert.match(cssTypes, /declare module "\*\.css"/);
});
