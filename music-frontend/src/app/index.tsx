import { useEffect } from "react";
import { Platform, StyleSheet, View } from "react-native";
import LandingDOM from "@/components/dom/LandingDOM";
import { colors } from "@/theme/colors";

export default function HomeLandingScreen() {
  useEffect(() => {
    if (Platform.OS === "web") {
      document.title = "Harmony Auralis — Phòng thu Piano thông minh & Chuyển soạn Bản nhạc";
    }
  }, []);

  return (
    <View style={styles.screen}>
      <LandingDOM dom={{ style: { flex: 1 }, scrollEnabled: false }} />
    </View>
  );
}

const styles = StyleSheet.create({
  screen: {
    flex: 1,
    backgroundColor: colors.background,
  },
});
