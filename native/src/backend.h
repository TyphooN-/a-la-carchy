#pragma once

#include <QProcess>
#include <QTimer>
#include <QVariantList>

class Backend final : public QObject {
    Q_OBJECT
    Q_PROPERTY(QVariantList rows READ rows NOTIFY changed)
    Q_PROPERTY(bool busy READ busy NOTIFY changed)
    Q_PROPERTY(bool failed READ failed NOTIFY changed)
    Q_PROPERTY(bool compared READ compared NOTIFY changed)
    Q_PROPERTY(bool supplied READ supplied CONSTANT)
    Q_PROPERTY(QString catalog READ catalog NOTIFY changed)
    Q_PROPERTY(QString previousCatalog READ previousCatalog NOTIFY changed)
    Q_PROPERTY(int retired READ retired NOTIFY changed)

public:
    explicit Backend(bool supplied = false, QByteArray baseline = {});
    ~Backend() override;
    QVariantList rows() const { return m_rows; }
    bool busy() const { return m_busy; }
    bool failed() const { return m_failed; }
    bool compared() const { return !m_previousCatalog.isEmpty(); }
    bool supplied() const { return m_supplied; }
    QString catalog() const { return m_catalog; }
    QString previousCatalog() const { return m_previousCatalog; }
    int retired() const { return m_retired; }
    Q_INVOKABLE void refresh();

    static constexpr int limit = 64 * 1024;

signals:
    void changed();

private:
    void drain();
    void finish(bool success);
    bool accept();
    QProcess m_process;
    QTimer m_timer;
    QVariantList m_rows;
    QByteArray m_baseline;
    QByteArray m_reply;
    QString m_catalog;
    QString m_previousCatalog;
    int m_retired = 0;
    const bool m_supplied;
    bool m_busy = false;
    bool m_failed = false;
    bool m_aborted = false;
};
