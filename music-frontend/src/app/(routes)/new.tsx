import { Redirect, type Href } from "expo-router";

export default function NewStudioRedirectScreen() {
  return <Redirect href={"/studio" as Href} />;
}
