import React, {useId, useState} from "react";
import {Alert, Button, Card, Form, Input, InputNumber, Modal, Popconfirm, Select, Space} from "antd";
import {PlusOutlined, SearchOutlined} from "@ant-design/icons";
import {useTranslation} from "react-i18next";

type OrderValues = {instrument: string; side: "BUY" | "SELL"; quantity: number; limit_price: string};

export function PaperOrderPanel({
  accounts, request,
}: {
  accounts: {id: string; label: string; canCancel: boolean}[];
  request: (action: string, body: Record<string, unknown>) => Promise<Record<string, unknown>>;
}): React.ReactElement | null {
  const {t} = useTranslation();
  const [form] = Form.useForm<OrderValues>();
  const accountLabel = useId(), receiptLabel = useId();
  const [active, setActive] = useState(false);
  const [accountID, setAccountID] = useState<string | undefined>(undefined);
  const [receipt, setReceipt] = useState("");
  const [status, setStatus] = useState("");
  const [filled, setFilled] = useState("");
  const [busy, setBusy] = useState(false);
  if (!accounts.length) return null;
  const account = accounts.find(item => item.id === accountID) ?? accounts[0];
  const invoke = async (action: string, values?: OrderValues) => {
    setBusy(true);
    setStatus("");
    setFilled("");
    try {
      const result = await request(action, {account_id: account.id, request_id: receipt, ...values});
      if (result.cancelled === true) return;
      setActive(false);
      setStatus(String(result.status));
      setFilled(String(result.filled_quantity));
    } catch {
      setActive(false);
      setStatus(action === "paper_submit" ? "uncertain" : "read_failed");
    } finally {
      setBusy(false);
    }
  };
  const uuid = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/;
  const newOrder = () => {
    const bytes = globalThis.crypto.getRandomValues(new Uint8Array(16));
    bytes[6] = (bytes[6] & 15) | 64;
    bytes[8] = (bytes[8] & 63) | 128;
    const hex = Array.from(bytes, byte => byte.toString(16).padStart(2, "0")).join("");
    setReceipt([hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join("-"));
    setStatus("");
    setFilled("");
    form.resetFields();
    setActive(true);
  };
  return <section aria-label={t("dataSources.paperOrders")}>
    <Card className="tr-broker-accounts tr-paper-order-panel" title={<h2>{t("dataSources.paperOrders")}</h2>}
      extra={<Button icon={<PlusOutlined aria-hidden="true"/>} disabled={busy || !globalThis.crypto?.getRandomValues}
        onClick={newOrder}>{t("dataSources.paperOrder")}</Button>}>
      <div className="tr-paper-order-fields">
        <div className="tr-paper-order-field">
          <span id={accountLabel}>{t("dataSources.paper")}</span>
          <Select aria-labelledby={accountLabel} value={account.id} disabled={busy || active}
            options={accounts.map(item => ({value: item.id, label: item.label}))} onChange={value => {
              setAccountID(value);
              setStatus("");
              setFilled("");
              setReceipt("");
            }}/>
        </div>
        <div className="tr-paper-order-field">
          <label htmlFor={receiptLabel}>{t("dataSources.paperReceipt")}</label>
          <Space.Compact className="tr-paper-order-lookup" block>
            <Input id={receiptLabel} value={receipt} disabled={busy || active} onChange={event => {
              setReceipt(event.target.value.trim());
              setStatus("");
              setFilled("");
            }}/>
            <Button icon={<SearchOutlined aria-hidden="true"/>} loading={busy && !active} disabled={!uuid.test(receipt) || active}
              onClick={() => void invoke("paper_order")}>{t("dataSources.paperRead")}</Button>
          </Space.Compact>
        </div>
      </div>
      {account.canCancel && ["submitted", "partially_filled", "uncertain"].includes(status) ?
        <Popconfirm title={t("dataSources.paperCancel")} onConfirm={() => invoke("paper_cancel")}>
          <Button disabled={busy || active || !uuid.test(receipt)}>{t("dataSources.paperCancel")}</Button>
        </Popconfirm> : null}
      {status ? <Alert type={status === "uncertain" || status === "read_failed" ? "warning" : "info"}
        message={t(`dataSources.paperStatus.${status}`)} description={filled ? t("dataSources.paperFilled", {filled}) : undefined}/> : null}
    </Card>
    <Modal open={active} title={t("dataSources.paperOrder")}
      okText={t("dataSources.paperSubmit")} cancelText={t("dataSources.cancel")} onCancel={() => {if (!busy) setActive(false);}}
      onOk={() => form.submit()} confirmLoading={busy} destroyOnHidden>
      <Form form={form} layout="vertical" initialValues={{side: "BUY", quantity: 1}} onFinish={values => void invoke("paper_submit", values)}>
        <Form.Item name="instrument" label={t("dataSources.symbol")}
          rules={[{required: true, pattern: /^(?!\.{1,2}$)[A-Za-z0-9._-]{1,64}$/}]}><Input maxLength={64}/></Form.Item>
        <Form.Item name="side" label={t("dataSources.paperSide")} rules={[{required: true}]}>
          <Select options={["BUY", "SELL"].map(value => ({value, label: t(`dataSources.paperSideValues.${value}`)}))}/>
        </Form.Item>
        <Form.Item name="quantity" label={t("dataSources.paperQuantity")} rules={[{required: true, type: "integer", min: 1, max: 999_999_999}]}>
          <InputNumber min={1} max={999_999_999} precision={0}/>
        </Form.Item>
        <Form.Item name="limit_price" label={t("dataSources.paperLimit")}
          rules={[{required: true, pattern: /^(?=.*[1-9])[0-9]{1,12}(\.[0-9]{1,8})?$/}]}><Input inputMode="decimal"/></Form.Item>
      </Form>
    </Modal>
  </section>;
}
