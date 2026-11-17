import React from "react";
import { Checkbox } from "antd";
import { useTranslation } from "react-i18next";
import "./output-choices.css";

type OutputChoicesProps = {
  label: string;
  options: { value: string; label: string }[];
  value: string[];
  onChange: (value: string[]) => void;
  disabled?: boolean;
};

export function OutputChoices({ label, options, value, onChange, disabled }: OutputChoicesProps): React.ReactElement {
  const { t } = useTranslation();
  const selected = options.filter(option => value.includes(option.value)).length;
  return <fieldset className="tr-output-choices" aria-label={label}>
    <p className="tr-output-count" role="status">{t("jobOutputs.selected", { count: selected, total: options.length })}</p>
    <Checkbox.Group value={value} options={options} disabled={disabled} onChange={onChange} />
  </fieldset>;
}
