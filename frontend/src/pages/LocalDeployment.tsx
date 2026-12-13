import { useState } from 'react';
import { Radio } from 'antd';
import { DownloadOutlined } from '@ant-design/icons';
import condaEnglish from '../../../env/local_site.en.md?url';
import condaChinese from '../../../env/local_site.zh-CN.md?url';
import dockerEnglish from '../../../env/local_site.docker.en.md?url';
import dockerChinese from '../../../env/local_site.docker.zh-CN.md?url';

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
      <p>{zh
        ? '命令行与资源管理器可通过 Anaconda.org 安装 svevi-local=1.0.4。整站部署需要配套的源码/JAR 包；请按对应教程获取安装包、校验文件和所需镜像。'
        : 'Install svevi-local=1.0.4 from Anaconda.org for the CLI and resource manager. For the complete website, follow the matching guide to obtain the source/JAR bundle, checksum and any required images.'}</p>
      <p>{zh
        ? '在自己的计算机上运行注释、浏览结果和导出文件，并安装私有注释资源。当前网页界面（包括本地网站）仅接受 GRCh37/GRCh38。本地 CLI 也支持 T2T-CHM13v2.0，但需安装对应的已验证资源；输入与参考资源的组装版本必须一致。'
        : 'Run annotation, browse results and export files on your own computer, with private annotation resources. The local CLI also supports T2T-CHM13v2.0 with matching validated resources; the current web interface, including local websites, accepts only GRCh37/GRCh38. Input and references must use the same assembly.'}</p>
      <p>{zh
        ? '准备匹配版本的 SVEvi 源码与文档中列出的依赖 JAR，并选择独立的数据目录。教程使用合成示例，不需要上传真实研究数据。'
        : 'Use a matching SVEvi source checkout and the dependency JARs listed in the guide. Choose a separate data directory. The tutorial uses synthetic examples, without uploading real research data.'}</p>
      {method === 'conda' ? <ol>
        <li>{zh ? '安装 Conda。按完整教程创建包含 Python 3.11、JDK 17、Maven 3.9 和 Node.js 22 的环境，并核对每个工具的实际路径。' : 'Install Conda. Follow the complete guide to create an environment with Python 3.11, JDK 17, Maven 3.9 and Node.js 22, then verify the actual tool paths.'}</li>
        <li>{zh ? '在该环境中使用 env/local_site.sh，依次运行 configure、preflight、build 和 demo；任一步失败就先检查日志。' : 'In that environment, use env/local_site.sh to run configure, preflight, build and demo in order. Resolve any failure before continuing.'}</li>
        <li>{zh ? '运行 start 和 check，打开打印出的本地网址，提交合成 VCF，核对命中、详情、TSV.gz 和离线 HTML。' : 'Run start and check, open the printed local URL and submit the synthetic VCF. Check matches, details, TSV.gz and offline HTML.'}</li>
      </ol> : <ol>
        <li>{zh ? '安装并启动 Docker Desktop 或兼容的 Docker Engine 与 Compose。确认引擎可访问，分配足够内存与磁盘。' : 'Install and start Docker Desktop, or a compatible Docker Engine with Compose. Verify daemon access and available memory and disk.'}</li>
        <li>{zh ? '按完整教程设置数据目录、用户 UID/GID 和端口。镜像公开后，同时使用 compose.local.yml 与 compose.release.yml 拉取配套前后端镜像。Windows 用户在 WSL2 的 Linux 终端执行。' : 'Set the data directory, UID/GID and port. Once the images are public, use both compose.local.yml and compose.release.yml to pull the matching frontend and backend images. On Windows, run commands in WSL2 Linux.'}</li>
        <li>{zh ? '在后端镜像内依次运行 init、doctor 和 demo，然后启动 Compose，在 http://127.0.0.1:8084/svevi/ 验证示例任务（更改端口时使用对应网址）。' : 'Run init, doctor and demo inside the backend image, then start Compose and verify the example task at http://127.0.0.1:8084/svevi/ (adjust for your chosen port).'}</li>
      </ol>}
      <p>{zh
        ? '添加私有注释资源：下载对应完整版，按照“私有资源”章节准备字段与坐标，转换为 SVEvi Format，安装到目录后更新资源配置并重启。教程包含七类区间/点位资源、基因结构、缺失值与精度检查，以及保留旧任务可读性的操作。'
        : 'For private annotations, download the matching complete guide. Its private-resource section covers fields and coordinates, conversion to SVEvi Format, catalog installation and restart, with seven interval/point resource families, gene structure, missing values, precision checks and preservation of historical tasks.'}</p>
      <div className="help-deployment-downloads" aria-label="Complete deployment guides">
        {guides.map(guide => <a key={`${guide.method}-${guide.language}`} href={guide.url}
          download={`SVEvi-local-deployment-${guide.method}.${guide.language}.md`}>
          <DownloadOutlined aria-hidden="true" /> {guide.label}
        </a>)}
      </div>
      <p className="help-deployment-note">{zh
        ? '以上四份下载为 Markdown 教程。请在配套源码目录执行命令；输入行数和长度上限的配置位于各教程第 3 节。默认仅供本机访问；公开部署需要另行配置访问控制、HTTPS 与备份。'
        : 'The four downloads are Markdown guides. Run commands from the matching source tree; see section 3 of each guide for input record and SV length limits. Defaults are for local access; public deployment requires separate access control, HTTPS and backup configuration.'}</p>
    </div>
  </>;
}
