import { Stack, usePathname } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { useEffect, useLayoutEffect } from "react";
import { Platform, StyleSheet, View } from "react-native";
import StudioDOM from "@/components/dom/StudioDOM";
import { ServerMaintenanceGate } from "@/components/layout/ServerMaintenanceGate";
import { startAuthSessionKeepAlive } from "@/features/auth/api";
import { colors } from "@/theme/colors";
import { getApiBase } from "@/components/dom/StudioRouteScreen";

const FAVICON_HREF = "/images/favicon.png?v=ha3";
const APPLE_TOUCH_ICON_HREF = "/images/favicon-192.png?v=ha3";

function isStudioWebRoute(path: string): boolean {
  return (
    path === "/studio" ||
    path === "/new" ||
    path === "/piano" ||
    path === "/projects" ||
    path === "/profile" ||
    path.startsWith("/profile/") ||
    path === "/admin" ||
    path.startsWith("/admin/") ||
    path === "/songscription" ||
    path.startsWith("/songscription/") ||
    path === "/explore" ||
    path.startsWith("/explore/") ||
    path === "/compose" ||
    path.startsWith("/compose/") ||
    path.startsWith("/p/")
  );
}

export default function RootLayout() {
  const path = usePathname();
  const showWebStudio = Platform.OS === "web" && isStudioWebRoute(path);

  useEffect(() => {
    if (Platform.OS !== "web") return;
    return startAuthSessionKeepAlive();
  }, []);

  useEffect(() => {
    if (Platform.OS !== "web" || typeof document === "undefined") return;
    const upsertLink = (rel: string, href: string, type?: string) => {
      let el = document.head.querySelector<HTMLLinkElement>(`link[rel="${rel}"]`);
      if (!el) {
        el = document.createElement("link");
        el.rel = rel;
        document.head.appendChild(el);
      }
      if (type) el.type = type;
      if (el.getAttribute("href") !== href) el.setAttribute("href", href);
    };
    upsertLink("icon", FAVICON_HREF, "image/png");
    upsertLink("shortcut icon", FAVICON_HREF, "image/png");
    upsertLink("apple-touch-icon", APPLE_TOUCH_ICON_HREF);
  }, []);

  useLayoutEffect(() => {
    if (Platform.OS !== "web") return;
    if (path === "/" || path === "/landing") {
      document.title = "Harmony Auralis — Phòng thu Piano thông minh & Chuyển soạn Bản nhạc";
      return;
    }
    const section = path === "/studio" || path === "/new" ? "Tạo bản nhạc mới"
      : path === "/piano" ? "Đàn Piano"
      : path.startsWith("/songscription") ? "Songscription"
      : path === "/explore" || path.startsWith("/explore/") ? "Khám phá"
      : path === "/compose" || path.startsWith("/compose/") ? "Sáng tác AI"
      : path === "/projects" ? "Dự án"
      : path === "/profile" || path.startsWith("/profile/") ? "Hồ sơ & Cài đặt"
      : path === "/admin/users" ? "Quản trị · Người dùng"
      : path === "/admin/jobs" ? "Quản trị · Tác vụ GPU"
      : path === "/admin/content" ? "Quản trị · Nội dung"
      : path === "/admin/account" ? "Quản trị · Tài khoản"
      : path === "/admin" || path.startsWith("/admin/") ? "Quản trị"
      : path.startsWith("/p/") ? "Phòng thu"
      : path === "/auth" ? "Đăng nhập"
      : "Harmony Auralis";
    document.title = `${section} - Harmony Auralis`;
  }, [path]);

  return (
    <View style={styles.shell}>
      <StatusBar style="dark" />
      {Platform.OS === "web" && (
        <View
          style={showWebStudio ? styles.studioVisible : styles.studioBackground}
          pointerEvents={showWebStudio ? "auto" : "none"}
        >
          <StudioDOM apiBase={getApiBase()} path={path} dom={{ style: { flex: 1 }, scrollEnabled: false }} />
        </View>
      )}
      <View style={showWebStudio ? styles.hiddenStack : styles.stackVisible}>
        <Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: colors.background } }} />
      </View>
      {Platform.OS === "web" && <ServerMaintenanceGate path={path} />}
    </View>
  );
}

const styles = StyleSheet.create({
  shell: { flex: 1, backgroundColor: colors.background },
  studioVisible: { flex: 1, width: "100%", height: "100%" },
  studioBackground: {
    position: "absolute",
    right: 0,
    bottom: 0,
    width: 320,
    height: 180,
    opacity: 0.001,
    zIndex: -1,
    overflow: "hidden",
  },
  stackVisible: { flex: 1 },
  hiddenStack: { display: "none" },
});
