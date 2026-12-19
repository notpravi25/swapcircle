import React from "react";
import { BookOpen, Headphones, Lamp, Shirt, GlassWater } from "lucide-react";

interface ItemIconProps {
  iconKey: "headphones" | "shirt" | "book" | "bottle" | "lamp";
  className?: string;
}

export const ItemIcon: React.FC<ItemIconProps> = ({
  iconKey,
  className = "w-6 h-6 text-[#4B3F46]",
}) => {
  switch (iconKey) {
    case "headphones":
      return <Headphones className={className} />;
    case "shirt":
      return <Shirt className={className} />;
    case "book":
      return <BookOpen className={className} />;
    case "bottle":
      return <GlassWater className={className} />;
    case "lamp":
    default:
      return <Lamp className={className} />;
  }
};
