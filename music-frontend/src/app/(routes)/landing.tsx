import { Redirect, type Href } from "expo-router";

export default function LegacyLandingRedirectScreen() {
  return <Redirect href={"/" as Href} />;
}
