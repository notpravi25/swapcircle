import React from "react";
import { RefreshCw } from "lucide-react";
import { NavTab } from "../../types/swapcircle";

interface NavbarProps {
  activeTab: NavTab;
  onSelectTab: (tab: NavTab) => void;
  hasUnreadMatch?: boolean;
}

const NAV_ITEMS: { id: NavTab; label: string }[] = [
  { id: "home", label: "Home" },
  { id: "my-items", label: "My items" },
  { id: "discover", label: "Discover" },
  { id: "circles", label: "Circles" },
  { id: "exchange", label: "Exchange" },
  { id: "impact", label: "Impact" },
  { id: "activity", label: "Activity" },
  { id: "profile", label: "Profile" },
  { id: "admin", label: "Admin preview" },
];

export const Navbar: React.FC<NavbarProps> = ({
  activeTab,
  onSelectTab,
  hasUnreadMatch = true,
}) => {
  return (
    <header className="sticky top-0 z-30 bg-[#FAF5EF]/95 backdrop-blur border-b border-[#EDE4D8]">
      <div className="max-w-5xl mx-auto px-4 sm:px-6 h-16 flex items-center justify-between gap-4">
        <button
          type="button"
          onClick={() => onSelectTab("home")}
          className="flex items-center gap-2 text-left group cursor-pointer"
        >
          <span className="w-7 h-7 rounded-full bg-[#F5E0D3] text-[#C86D44] flex items-center justify-center">
            <RefreshCw className="w-4 h-4" />
          </span>
          <span className="font-display text-lg font-bold tracking-tight text-[#2A2226]">
            SwapCircle
          </span>
        </button>

        <nav className="hidden lg:flex items-center gap-1 overflow-x-auto">
          {NAV_ITEMS.map((item) => {
            const isActive = activeTab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => onSelectTab(item.id)}
                className={`relative whitespace-nowrap px-2 py-1.5 rounded-full text-sm font-medium transition-colors cursor-pointer ${
                  isActive
                    ? "bg-[#E6DFF0] text-[#3B263D]"
                    : "text-[#5B4F55] hover:bg-[#EFE7DD]"
                }`}
              >
                {item.label}
                {item.id === "circles" && hasUnreadMatch && !isActive && (
                  <span className="absolute top-1.5 right-2 w-1.5 h-1.5 rounded-full bg-[#C86D44]" />
                )}
              </button>
            );
          })}
        </nav>

        <div className="w-9 h-9 rounded-full bg-[#5C3B5E] text-white text-sm font-semibold flex items-center justify-center shadow-xs">
          Y
        </div>
      </div>

      {/* Mobile navigation */}
      <nav className="flex lg:hidden items-center px-2 pb-2 gap-1 overflow-x-auto">
        {NAV_ITEMS.map((item) => {
          const isActive = activeTab === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => onSelectTab(item.id)}
              className={`px-3 py-1 rounded-full text-xs font-medium whitespace-nowrap ${
                isActive ? "bg-[#E6DFF0] text-[#3B263D]" : "text-[#5B4F55]"
              }`}
            >
              {item.label}
            </button>
          );
        })}
      </nav>
    </header>
  );
};
