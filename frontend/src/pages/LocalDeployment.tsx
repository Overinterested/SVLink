import { useState } from 'react';
import { Radio } from 'antd';
import { DownloadOutlined } from '@ant-design/icons';
import condaEnglish from '../../../env/local_site.en.md?url';
import condaChinese from '../../../env/local_site.zh-CN.md?url';
import dockerEnglish from '../../../env/local_site.docker.en.md?url';
import dockerChinese from '../../../env/local_site.docker.zh-CN.md?url';

const archive = import.meta.env.VITE_SVLINK_HOSTED === 'true'
  ? import.meta.env.BASE_URL + 'downloads/svlink-local-site-1.0.4.tar.gz'
  : 'https://pog.fudan.edu.cn/svlink/downloads/svlink-local-site-1.0.4.tar.gz';

const guides = [
  { method: 'conda', language: 'en', label: 'Conda · English', url: condaEnglish },
  { method: 'conda', language: 'zh-CN', label: 'Conda · 中文', url: condaChinese },
  { method: 'docker', language: 'en', label: 'Docker · English', url: dockerEnglish },
  { method: 'docker', language: 'zh-CN', label: 'Docker · 中文', url: dockerChinese },
];

export default function LocalDeployment() {
  const [language, setLanguage] = useState<'en' | 'zh'>('en');
  const [method, setMethod] = useState<'conda' | 'docker'>('conda');
  const zh = language === 'zh';
  return <>
    <div className="help-deployment-controls">
      <Radio.Group aria-label="Deployment method" value={method}
        onChange={event => setMethod(event.target.value)} optionType="button" buttonStyle="solid"
        options={[{ label: 'Conda', value: 'conda' }, { label: 'Docker', value: 'docker' }]} />
      <Radio.Group className="help-language" aria-label="Deployment tutorial language"
        value={language} onChange={event => setLanguage(event.target.value)}
        optionType="button" buttonStyle="solid"
        options={[{ label: 'English', value: 'en' }, { label: '中文', value: 'zh' }]} />
    </div>
    <div className="help-deployment-document" lang={zh ? 'zh-CN' : 'en'}>
      <h4>{zh ? `通过 ${method === 'conda' ? 'Conda' : 'Docker'} 运行完整网站` : `Run the complete website with ${method === 'conda' ? 'Conda' : 'Docker'}`}</h4>
      <p>
        {zh ? '下载 ' : 'Download the '}
        <a href={archive}>
          {zh ? 'SVLink 1.0.4 源码包（含三个 JAR）' : 'SVLink 1.0.4 source bundle with three JARs'}
        </a>
        {zh ? ' 和 ' : ' and its '}
        <a href={archive + '.sha256'} target="_blank" rel="noreferrer">
          {zh ? 'SHA-256 校验文件' : 'SHA-256 checksum'}
        </a>
        {zh
          ? '。先核对压缩包，再解压并在源码根目录校验 manifest.sha256。请把数据放在源码目录之外。'
          : '. Verify the archive before extracting it, then check manifest.sha256 from the extracted root. Keep data outside the source directory.'}
      </p>
      <p>{zh
        ? '在自己的计算机上运行注释、浏览结果和导出文件，并安装私有注释资源。当前网页界面（包括本地网站）仅接受 GRCh37/GRCh38。本地 CLI 也支持 T2T-CHM13v2.0，但需安装对应的已验证资源；输入与参考资源的组装版本必须一致。'
        : 'Run annotation, browse results and export files on your own computer, with private annotation resources. The local CLI also supports T2T-CHM13v2.0 with matching validated resources; the current web interface, including local websites, accepts only GRCh37/GRCh38. Input and references must use the same assembly.'}</p>
      {method === 'conda' ? <ol>
        <li>{zh
          ? '按教程设置 SVLINK_CONDA_PREFIX，用 env/conda/environment.yml 创建 Conda 环境，核对 Python 3.11、JDK 17、Maven 3.9 和 Node.js 22 的路径。'
          : 'Set SVLINK_CONDA_PREFIX as shown in the guide. Create the environment from env/conda/environment.yml and verify the paths to Python 3.11, JDK 17, Maven 3.9 and Node.js 22.'}</li>
        <li>
          {zh ? '从源码根目录运行 ' : 'From the extracted root, run '}
          <code>conda run --prefix "$SVLINK_CONDA_PREFIX" python -m pip install --no-deps .</code>
          {zh ? '，安装随包的 CLI 和资源管理器。' : ' to install the bundled CLI and resource manager.'}
        </li>
        <li>{zh ? '在该环境中使用 env/local_site.sh，依次运行 configure、preflight、build 和 demo；任一步失败就先检查日志。' : 'In that environment, use env/local_site.sh to run configure, preflight, build and demo in order. Resolve any failure before continuing.'}</li>
        <li>{zh ? '运行 start 和 check，打开打印出的本地网址，提交合成 VCF，核对命中、详情、TSV.gz 和离线 HTML。' : 'Run start and check, open the printed local URL and submit the synthetic VCF. Check matches, details, TSV.gz and offline HTML.'}</li>
      </ol> : <ol>
        <li>{zh
          ? '启动支持 Compose v2 的 Docker，按教程设置 SVLINK_PROJECT、数据目录、UID/GID、标签和端口。Windows 用户请在 WSL2 的 Linux 终端执行。'
          : 'Start Docker with Compose v2 and set SVLINK_PROJECT, the data directory, UID/GID, image tag and port as shown in the guide. On Windows, use a WSL2 Linux shell.'}</li>
        <li>
          {zh ? '从源码根目录运行 ' : 'From the extracted root, run '}
          <code>docker compose -p "$SVLINK_PROJECT" -f env/docker/compose.local.yml build backend frontend</code>
          {zh ? '，在本机构建两个镜像。' : ' to build both images locally.'}
        </li>
        <li>{zh
          ? '在后端容器内依次运行 init、doctor 和 demo，再启动整站并运行 check。默认访问 http://127.0.0.1:8084/svlink/，提交合成 VCF 验证示例任务。'
          : 'Run init, doctor and demo in the backend container, then start both services and run check. Submit the synthetic VCF at the local site (default http://127.0.0.1:8084/svlink/).'}
        </li>
      </ol>}
      <p>{zh
        ? '完整教程第 6、7 节介绍如何准备私有资源、核对字段与坐标、转换为 SVLink Format、更新资源目录并重启，涵盖七类资源、基因结构、缺失值、精度检查和历史任务访问。'
        : 'Sections 6 and 7 of each guide cover private resources, from checking fields and coordinates to converting to SVLink Format, updating the catalog and restarting. They cover seven resource families, gene structure, missing values, precision and access to historical tasks.'}</p>
      <div className="help-deployment-downloads" aria-label="Complete deployment guides">
        {guides.map(guide => <a key={`${guide.method}-${guide.language}`} href={guide.url}
          download={`SVLink-local-deployment-${guide.method}.${guide.language}.md`}>
          <DownloadOutlined aria-hidden="true" /> {guide.label}
        </a>)}
      </div>
      <p className="help-deployment-note">{zh
        ? '以上四份 Markdown 教程的第 3 节说明如何配置输入记录数和 SV 长度上限。默认仅供本机访问；公开部署需要另行配置访问控制、HTTPS 与备份。'
        : 'See section 3 of each Markdown guide for input record and SV length limits. Defaults are for local access; public deployment requires separate access control, HTTPS and backup configuration.'}</p>
    </div>
  </>;
}
