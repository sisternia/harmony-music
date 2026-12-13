import { Link, Stack, type Href } from "expo-router";
import { StyleSheet, Text, View } from "react-native";
import { colors } from "@/theme/colors";

export default function NotFoundScreen() {
  return (
    <>
      <Stack.Screen options={{ title: "Không tìm thấy trang - Harmony Auralis" }} />
      <View style={styles.container}>
        <Text style={styles.title}>Trang bạn tìm không tồn tại.</Text>

        <View style={styles.linksRow}>
          <Link href={"/" as Href} style={styles.link}>
            <Text style={styles.linkText}>Về trang chủ</Text>
          </Link>
          <Link href={"/studio" as Href} style={styles.link}>
            <Text style={styles.linkText}>Mở phòng thu</Text>
          </Link>
        </View>
      </View>
    </>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
    padding: 20,
    backgroundColor: colors.background,
  },
  title: { fontSize: 20, fontWeight: "bold", color: colors.text },
  linksRow: {
    flexDirection: "row",
    gap: 20,
    marginTop: 15,
  },
  link: {
    paddingVertical: 12,
  },
  linkText: {
    fontSize: 14,
    fontWeight: "600",
    color: colors.primary,
  },
});
