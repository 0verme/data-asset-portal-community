import { Input } from "../../ui/index.ts";
import { Icon } from "../ui.tsx";

interface AdminDirectoryFilterProps {
  label: string;
  value: string;
  onChange: (value: string) => void;
}

export function AdminDirectoryFilter({ label, value, onChange }: AdminDirectoryFilterProps) {
  return (
    <div className="admin-directory-filter">
      <Icon name="search" size={15} />
      <Input type="search" aria-label={label} placeholder={label} autoComplete="off" value={value}
        onChange={event => onChange(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter" && !event.nativeEvent.isComposing) event.preventDefault();
        }}
      />
    </div>
  );
}
