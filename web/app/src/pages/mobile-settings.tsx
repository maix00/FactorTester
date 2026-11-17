import React from "react";
import { RightOutlined } from "@ant-design/icons";
import { useTranslation } from "react-i18next";
import { SettingsSection } from "../components/settings-section.tsx";
import { visibleSettingsSections, settingsSectionLabelKey, type SettingsSectionID } from "../settings-model.ts";
import { useAuth } from "../auth.tsx";
import { PageIcon } from "../icon.tsx";
import { ObjectReferenceProvider } from "../components/object-reference-provider.tsx";

export type MobileSettingSection = SettingsSectionID;

export function MobileSettingsPage({ onOpen }: { onOpen: (section: MobileSettingSection) => void }): React.ReactElement {
  const { t } = useTranslation();
  const {session}=useAuth();const sections: {id:MobileSettingSection;icon:string}[]=visibleSettingsSections({manager:Boolean(session?.capabilities?.manager),superAdmin:session?.role==="super_admin"}).filter(item=>item.id!=="workspace");
  return (
    <section className="tr-mobile-workspace tr-mobile-settings-index" aria-label={t("settingsPanel.title")}>
      <div className="tr-mobile-open-list">
        {sections.map(({id:section,icon}) => (
          <button key={section} type="button" className="tr-mobile-open-row" onClick={() => onOpen(section)}>
            <span className="tr-mobile-open-icon"><PageIcon name={icon} /></span>
            <span>{t(settingsSectionLabelKey(section, window))}</span>
            <RightOutlined className="tr-mobile-open-route" aria-hidden="true" />
          </button>
        ))}
      </div>
    </section>
  );
}

export function MobileSettingDetail({ section }: { section: MobileSettingSection }): React.ReactElement {
  return (
    <ObjectReferenceProvider><div className="tr-mobile-settings-detail">
      <div className="tr-mobile-settings-body">
        <SettingsSection key={section} section={section}/>
      </div>
    </div></ObjectReferenceProvider>
  );
}
